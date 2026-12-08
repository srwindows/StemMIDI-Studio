"""Small real neural predictors for chord, melody and bass tokens.

Trained on locally-owned MIDI with independent song-level holdout.
NumPy MLP + Adam; no cloud inference and no raw MIDI in model artifacts.
"""
from __future__ import annotations
import json,math,os,random
from pathlib import Path
import numpy as np

SIZES={"chord":24,"melody":13,"bass":13}

def active_model_dir():
    override=os.environ.get("STEMMIDI_NEURAL_MUSIC_HOME")
    if override:return Path(override).expanduser()
    if os.name=="nt":
        root=Path(os.environ.get("LOCALAPPDATA",Path.home()/"AppData/Local"))
        return root/"StemMIDI Studio"/"models"/"neural_music"
    if os.uname().sysname=="Darwin":
        return (Path.home()/"Library/Application Support/StemMIDI Studio"
                /"models/neural_music")
    return (Path.home()/".local/share/StemMIDI Studio"
            /"models/neural_music")

def candidate_path():
    return active_model_dir()/"candidate_neural_music_v1.npz"

def _softmax(z):
    z=z-np.max(z,axis=1,keepdims=True)
    out=np.exp(np.clip(z,-45,45))
    return out/np.sum(out,axis=1,keepdims=True)

def _forward(params,x):
    h=np.tanh(x@params["w1"]+params["b1"])
    z=h@params["w2"]+params["b2"]
    return _softmax(z),h

def _loss(params,x,y):
    scores,_=_forward(params,x)
    return float(-np.log(scores[np.arange(len(y)),y]+1.e-10).mean())

def initialize(width,outputs,seed):
    rg=np.random.default_rng(seed)
    n_hidden=112 if width>=70 else 96
    return dict(w1=rg.normal(0,(2/(width+n_hidden))**.5,
                   size=(width,n_hidden)).astype("float32"),
                b1=np.zeros((n_hidden,),dtype="float32"),
                w2=rg.normal(0,(2/(n_hidden+outputs))**.5,
                   size=(n_hidden,outputs)).astype("float32"),
                b2=np.zeros((outputs,),dtype="float32"))

def train_head(x_train,y_train,x_valid,y_valid,*,role,seed=27,
               epochs=5,batch=512,learning_rate=.004,
               initial_params=None):
    if role not in SIZES:raise ValueError("Unknown role")
    if len(x_train)<1500 or len(x_valid)<100:
        raise ValueError("Insufficient independent songs for validation")
    x_train=np.asarray(x_train,dtype="float32")
    y_train=np.asarray(y_train,dtype="int64")
    x_valid=np.asarray(x_valid,dtype="float32")
    y_valid=np.asarray(y_valid,dtype="int64")
    inputs=x_train.shape[1];out=SIZES[role]
    params=initialize(inputs,out,seed)
    if initial_params is not None:
        # Warm start: continue adapting existing weights, with lower LR.
        # The training corpus still includes old and new songs to reduce
        # catastrophic forgetting. Manual review remains mandatory.
        if all(k in initial_params and
               initial_params[k].shape==v.shape
               for k,v in params.items()):
            params={k:np.asarray(initial_params[k],dtype="float32").copy()
                    for k in params}
            learning_rate=min(learning_rate,.0017)
    rng=np.random.default_rng(seed)
    state={key:(np.zeros_like(value),np.zeros_like(value))
           for key,value in params.items()}
    best=1e8
    best_params=None
    history=[]
    step=0
    for epoch in range(int(epochs)):
        idx=rng.permutation(len(y_train))
        for off in range(0,len(idx),batch):
            part=idx[off:off+batch]
            x=x_train[part]
            y=y_train[part]
            probs,hidden=_forward(params,x)
            batch_size=len(y)
            dz=probs.copy()
            dz[np.arange(batch_size),y]-=1
            dz/=batch_size
            grads={}
            grads["w2"]=hidden.T@dz+.00002*params["w2"]
            grads["b2"]=dz.sum(axis=0)
            dh=(dz@params["w2"].T)*(1-hidden*hidden)
            grads["w1"]=x.T@dh+.00002*params["w1"]
            grads["b1"]=dh.sum(axis=0)
            step+=1
            beta1,beta2=.9,.999
            for key,param in params.items():
                momentum,variance=state[key]
                momentum[:]=beta1*momentum+(1-beta1)*grads[key]
                variance[:]=beta2*variance+(1-beta2)*(grads[key]**2)
                corrected_m=momentum/(1-beta1**step)
                corrected_v=variance/(1-beta2**step)
                param-=learning_rate*corrected_m/(np.sqrt(corrected_v)+1e-8)
        validation=_loss(params,x_valid,y_valid)
        training=_loss(params,x_train[:min(20000,len(x_train))],
                       y_train[:min(20000,len(y_train))])
        history.append((round(training,5),round(validation,5)))
        print("EPOCH",role,epoch+1,"TRAIN_CE",round(training,5),
              "VAL_CE",round(validation,5),flush=True)
        if validation<best:
            best=validation
            best_params={k:v.copy() for k,v in params.items()}
        elif epoch>=2 and validation>best*.995:
            break
    return best_params,history

def evaluate(params,x,y):
    x=np.asarray(x,dtype="float32")
    y=np.asarray(y,dtype="int64")
    prob,_=_forward(params,x)
    return {
        "cross_entropy":round(float(-np.log(
            prob[np.arange(len(y)),y]+1e-10).mean()),5),
        "accuracy_percent":round(float(
            100*(prob.argmax(axis=1)==y).mean()),3),
        "brier":round(float(np.mean(np.sum(
            (prob-np.eye(prob.shape[1])[y])**2,axis=1))),5),
        "evaluated_tokens":int(len(y))
    }

def unigram_baseline(y_train,y_test,classes):
    a=np.bincount(np.asarray(y_train,dtype=int),
                  minlength=classes).astype(float)+.5
    probs=a/a.sum()
    obs=np.asarray(y_test,dtype=int)
    return {"cross_entropy":round(float(-np.log(probs[obs]).mean()),5),
            "accuracy_percent":round(100*float(np.mean(
                obs==int(np.argmax(probs)))),3)}

def save_candidate(path,models,report):
    target=Path(path)
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_symlink():raise ValueError("Symlink not allowed")
    arrays={}
    for role,params in models.items():
        for key,value in params.items():
            arrays[f"{role}_{key}"]=value.astype("float16")
    arrays["_schema_version"]=np.array([1],dtype=np.int32)
    import tempfile
    fd,temp=tempfile.mkstemp(prefix=".neural_candidate_",suffix=".npz",
                              dir=target.parent)
    os.close(fd)
    try:
        np.savez_compressed(temp,**arrays)
        with np.load(temp,allow_pickle=False) as checked:
            assert len(checked.files)==13
            assert int(checked["_schema_version"][0])==1
        os.replace(temp,target)
    finally:Path(temp).unlink(missing_ok=True)
    meta=target.with_suffix(".json")
    tmp=meta.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),
                   encoding="utf8")
    os.replace(tmp,meta)
    return target

class NeuralMusicModel:
    def __init__(self,path=None):
        if path is None:
            from neural_music_registry import get_approved
            path=get_approved() or candidate_path()
        target=Path(path)
        if not target.is_file() or target.is_symlink():
            raise FileNotFoundError(
                "El modelo multipista neuronal no está entrenado o instalado")
        if target.stat().st_size>25_000_000:
            raise ValueError("Archivo neuronal fuera del límite establecido")
        self.params={}
        with np.load(target,allow_pickle=False) as store:
            if int(store["_schema_version"][0])!=1:
                raise ValueError("Versión de arquitectura desconocida")
            for role in SIZES:
                self.params[role]={key:
                    np.asarray(store[f"{role}_{key}"],dtype="float32")
                    for key in ("w1","b1","w2","b2")}
                val=self.params[role]
                if (val["w1"].ndim!=2 or
                    val["w2"].ndim!=2 or
                    val["w1"].shape[1]!=val["w2"].shape[0] or
                    val["w2"].shape[1]!=SIZES[role]):
                    raise ValueError("Pesos neuronales incompatibles")
                if not all(np.isfinite(a).all() for a in val.values()):
                    raise ValueError("El modelo contiene valores no válidos")
        self.path=target
        self.validation_report={}
        rep=target.with_suffix(".json")
        if rep.is_file() and rep.stat().st_size<100_000:
            self.validation_report=json.loads(rep.read_text("utf8"))

    def probabilities(self,role,features):
        val=np.asarray(features,dtype="float32")
        if val.ndim==1:val=val.reshape(1,-1)
        if val.shape[1]!=self.params[role]["w1"].shape[0]:
            raise ValueError("Dimensión de contexto musical incorrecta")
        return _forward(self.params[role],val)[0]

    def sample(self,role,features,rng=None,temperature=1.,
               exclusions=()):
        rg=rng or np.random.default_rng()
        p=self.probabilities(role,features)[0]
        p=np.maximum(1.e-8,p)
        p=np.exp(np.log(p)/max(.30,min(2.,temperature)))
        p[list(exclusions)]=0
        if p.sum()==0:raise ValueError("No available note classes")
        p=p/p.sum()
        return int(rg.choice(len(p),p=p))

def available():
    try:
        NeuralMusicModel()
        return True
    except (ValueError,KeyError,OSError,FileNotFoundError):
        return False
