from __future__ import annotations
import pathlib,sys,json,os,signal,uuid,time,hashlib,secrets
from session_store import Session
from director_history import HistoryMixin
from director_prompt_sync import PromptSync
import sqlite3
from PySide6.QtCore import QProcess,QProcessEnvironment,QTimer,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPlainTextEdit,QPushButton,QSpinBox,QMessageBox,QApplication,QComboBox,QCheckBox
P=__import__("pathlib").Path(__import__("os").environ["STEMMIDI_ENGINE_ROOT"]).resolve();H=P.parent
# Use the exact validated interpreter, recorded by the local installer.
PYTHON=pathlib.Path((P/'engine_python.txt').read_text().strip())
PREFIX='STEMMIDI_CONSOLIDATED:'
def checked_artifact(answer,kind):
 if kind not in ('midi','wav','result','bass_wav','voice_wav','voice_mix','voice_midi'):raise ValueError('Tipo de archivo inválido')
 artifact=answer['artifact_id']
 if not isinstance(artifact,str) or len(artifact)!=32 or any(x not in '0123456789abcdef' for x in artifact):raise ValueError('Identificador inválido')
 from director_history import root_for
 root=root_for(artifact)
 f=pathlib.Path(answer[kind])
 if root.is_symlink() or f.is_symlink() or f.resolve().parent!=root.resolve() or not f.is_file():raise ValueError('Ruta inválida')
 with f.open('rb') as stream:
  if hashlib.file_digest(stream,'sha256').hexdigest()!=answer[kind+'_sha']:raise ValueError('Archivo alterado')
 return f.resolve()
class ConsolidatedPage(QWidget,HistoryMixin):
 def __init__(self,dialog):
  super().__init__(dialog);self.dialog=dialog;self.tab=dialog.tab;self.job=None;self.pending=None;self.answer=None;self.stopping=False;self.action=None;self.auto_pending=False;self.automatic=False;self.buffer='';self.err='';self.start_time=0.;self.done_time=0.;self.revision=None;self.learning_candidate=None;self.learning_history=False
  layout=QVBoxLayout(self);title=QLabel('Director neuronal consolidado · V467');layout.addWidget(title)
  text=QLabel('Motor experimental: composición, armonía, instrumentación, interpretación y autocrítica. El candidato nuevo no se activa sin aprobación.');text.setWordWrap(True);layout.addWidget(text)
  from catalog_router import CAT,header,progress
  self.catalog_genre=QComboBox();self.catalog_style=QComboBox();self.catalog_genre.addItem('Desde el prompt',None)
  for g in sorted(CAT,key=str.casefold):self.catalog_genre.addItem(g,g)
  row=QHBoxLayout();row.addWidget(QLabel('Género'));row.addWidget(self.catalog_genre);row.addWidget(QLabel('Subgénero'));row.addWidget(self.catalog_style);layout.addLayout(row)
  self.catalog_info=QLabel('Selecciona un género o escríbelo en el prompt.');self.catalog_info.setWordWrap(True);layout.addWidget(self.catalog_info)
  self.catalog_genre.currentIndexChanged.connect(self.refresh_catalog);self.catalog_style.currentIndexChanged.connect(self.catalog_status);self.refresh_catalog()
  self.fusion_genre=QComboBox();self.fusion_style=QComboBox();self.fusion_genre.addItem('Sin fusión',None)
  for g in sorted(CAT,key=str.casefold):self.fusion_genre.addItem(g,g)
  self.fusion_share=QSpinBox();self.fusion_share.setRange(20,80);self.fusion_share.setValue(50);self.fusion_share.setSuffix(' %')
  row=QHBoxLayout();row.addWidget(QLabel('Fusionar con'));row.addWidget(self.fusion_genre);row.addWidget(self.fusion_style);row.addWidget(QLabel('Primer estilo'));row.addWidget(self.fusion_share);layout.addLayout(row)
  self.fusion_genre.currentIndexChanged.connect(self.refresh_fusion);self.refresh_fusion()
  self.engine_choice=QComboBox();self.engine_choice.addItem('V467 · coordinación validada','catalog');self.engine_choice.addItem('V429 · no distribuible sin corpus','legacy');self.engine_choice.model().item(1).setEnabled(False);self.engine_choice.model().item(1).setToolTip('El motor experimental anterior requiere datos de entrenamiento que no se distribuyen.');layout.addWidget(self.engine_choice)
  self.build_library();layout.addWidget(self.preset_panel)
  self.prompt=QPlainTextEdit('Pop, 32 compases, a 100 BPM');self.prompt.setMaximumHeight(110);layout.addWidget(self.prompt)
  # Research-only controls insert explicit directives in the saved prompt.
  self.trial_emotion=QComboBox()
  for name,k in [('Sin emoción',''),('Alegre','alegre'),('Triste','triste'),('Romántico','romantico'),('Tranquilo','tranquilo'),('Enfadado','enfadado'),('Majestuoso','majestuoso'),('Cálido','calido'),('Divertido','divertido'),('Excitante','excitante'),('Miedo','miedo'),('Relajado','relajado')]:self.trial_emotion.addItem(name,k)
  def add_trial_emotion():
   import re
   if self.job or self.stopping:return
   k=self.trial_emotion.currentData();txt=re.sub(r'(?i)emoci[oó]n\s+xmidi\s*:[^;]*(?:;|$)', '',self.prompt.toPlainText()).strip()
   if k:self.prompt.setPlainText(txt+(' ' if txt.endswith(';') else '; ')+'emoción XMIDI: '+k+';')
   else:self.prompt.setPlainText(txt)
   self.status.setText(('Emoción aplicada al prompt: '+self.trial_emotion.currentText()+'.' if k else 'Emoción eliminada del prompt.')+' Pulsa Generar composición para escuchar el nuevo resultado.')
  def sync_trial_emotion():
   import re,unicodedata
   match=re.search(r'(?i)emoci[oó]n\s+xmidi\s*:\s*([^;]+);',self.prompt.toPlainText())
   val=''.join(c for c in unicodedata.normalize('NFKD',match[1].strip().lower()) if not unicodedata.combining(c)) if match else ''
   from PySide6.QtCore import QSignalBlocker
   with QSignalBlocker(self.trial_emotion):self.trial_emotion.setCurrentIndex(max(0,self.trial_emotion.findData(val)))
  self.prompt.textChanged.connect(sync_trial_emotion)
  def add_trial_drum():
   import re
   txt=re.sub(r'(?i)bater[ií]a\s+neuronal\s*:[^;]+;', '',self.prompt.toPlainText()).strip()
   if txt==self.prompt.toPlainText().strip():txt+='; batería neuronal: activada;'
   self.prompt.setPlainText(txt)
  self.trial_emotion.currentIndexChanged.connect(lambda _:add_trial_emotion())
  self.trial_emotion_button=QPushButton('Aplicar emoción al prompt');self.trial_emotion_button.clicked.connect(add_trial_emotion);self.trial_emotion_button.setToolTip('Aplica la emoción a la próxima generación. Después pulsa Generar composición; el archivo anterior se conserva.')
  self.trial_drum_button=QPushButton('Activar/desactivar batería neuronal');self.trial_drum_button.clicked.connect(add_trial_drum)
  trialrow=QHBoxLayout();trialrow.addWidget(self.trial_emotion);trialrow.addWidget(self.trial_emotion_button);trialrow.addWidget(self.trial_drum_button);layout.addLayout(trialrow)
  trialnote=QLabel('V467: fraseo y coordinación por rutas contrastadas; XMIDI aporta dinámica en géneros validados. Batería neuronal: patrones Punk y dinámica en rutas compatibles.');trialnote.setWordWrap(True);layout.addWidget(trialnote)

  self.critique_choice=QComboBox();self.critique_choice.addItem('Evaluar (sin modificar)', 'evaluar');self.critique_choice.addItem('Evaluar y corregir selectivamente','corregir')
  row=QHBoxLayout();row.addWidget(QLabel('Autocrítica'));row.addWidget(self.critique_choice);layout.addLayout(row)
  self.critique_summary=QLabel('');self.critique_summary.setWordWrap(True);layout.addWidget(self.critique_summary)
  self.planning_choice=QComboBox();self.planning_choice.addItem('Planificación anterior','legacy');self.planning_choice.addItem('Planificación global (rutas calibradas)','global')
  row=QHBoxLayout();row.addWidget(QLabel('Planificación'));row.addWidget(self.planning_choice);layout.addLayout(row)
  self.planning_summary=QLabel('');self.planning_summary.setWordWrap(True);layout.addWidget(self.planning_summary)
  self.melodic_choice=QComboBox();self.melodic_choice.addItem('Melodía anterior','legacy');self.melodic_choice.addItem('Desarrollo de largo alcance','development')
  self.melodic_presets=QComboBox();self.melodic_presets.addItem('Ejemplos melódicos',None)
  try:
   for key,vs in json.loads((H/'intensive_v444_melodic_development'/'QA_ROLLOUT_V444.json').read_text())['routes'].items():
    for v in vs:self.melodic_presets.addItem(v['label'],v)
  except (OSError,ValueError,KeyError):pass
  row=QHBoxLayout();row.addWidget(QLabel('Melodía'));row.addWidget(self.melodic_choice);row.addWidget(self.melodic_presets);self.load_melodic=QPushButton('Cargar');self.load_melodic.clicked.connect(self.load_melodic_example);row.addWidget(self.load_melodic);layout.addLayout(row)
  self.melodic_summary=QLabel('');self.melodic_summary.setWordWrap(True);layout.addWidget(self.melodic_summary)
  self.tension_choice=QComboBox();self.tension_choice.addItem('Armonía anterior','legacy');self.tension_choice.addItem('Tensión y resolución aprendidas','expressive')
  self.tension_presets=QComboBox();self.tension_presets.addItem('Ejemplos de tensión y cadencias',None)
  try:
   for key,v in json.loads((H/'intensive_v445_harmonic_tension'/'QA_ROLLOUT_V445.json').read_text())['routes'].items():
    if v['status']=='verified':self.tension_presets.addItem(key.replace('|*','').replace('|',' - '),{'prompt':v['prompt'],'seed':v['seed'],'tension':True})
  except (OSError,ValueError,KeyError):pass
  self.tension_presets.addItem('Balada · cadencias auténtica, plagal y semicadencia',{'prompt':'Balada, 32 compases, en Do mayor, solo piano y flauta y bajo acústico; protagonista: flauta; cadencias: 9 autentica, 17 plagal, 25 semicadencia;','seed':42,'tension':False})
  self.tension_presets.addItem('Flamenco · resolución frigia',{'prompt':'Flamenco, 32 compases, en Mi frigio dominante, solo guitarra flamenca y flauta; protagonista: flauta; cadencias: 9 frigia, 17 frigia, 25 frigia;','seed':42,'tension':False})
  row=QHBoxLayout();row.addWidget(QLabel('Tensión'));row.addWidget(self.tension_choice);row.addWidget(self.tension_presets);self.load_tension=QPushButton('Cargar');self.load_tension.clicked.connect(self.load_tension_example);row.addWidget(self.load_tension);layout.addLayout(row)
  self.tension_summary=QLabel('');self.tension_summary.setWordWrap(True);layout.addWidget(self.tension_summary)
  self.expression_choice=QComboBox();self.expression_choice.addItem('Expresión anterior','legacy');self.expression_choice.addItem('Expresión coordinada','coordinated')
  self.breath_choice=QComboBox();self.breath_choice.addItem('Respiración anterior','legacy');self.breath_choice.addItem('Pausas de frase','phrase');self.dynamic_choice=QComboBox();self.dynamic_choice.addItem('Dinámica anterior','legacy');self.dynamic_choice.addItem('Fraseo dinámico','phrase');self.rubato_choice=QComboBox();self.rubato_choice.addItem('Tempo constante','legacy');self.rubato_choice.addItem('Rubato suave','soft')
  self.expression_presets=QComboBox();self.expression_presets.addItem('Ejemplos expresivos',None)
  try:
   for key,v in json.loads((H/'intensive_v446_expressive_director'/'QA_ROLLOUT_V446.json').read_text())['routes'].items():
    if v['status']=='verified':self.expression_presets.addItem(key.replace('|*','').replace('|',' - '),{'prompt':v['prompt'],'seed':v['seed'],'expression':True,'rubato':False})
  except (OSError,ValueError,KeyError):pass
  self.expression_presets.addItem('Balada · dinámica de frase y rubato',{'prompt':'Balada, a 75 BPM, solo piano y flauta y bajo acústico; estructura: intro 4, tema 8, estribillo 8, puente 4, final 8;','seed':42,'expression':False,'rubato':True,'dynamics':True})
  self.expression_presets.addItem('Jazz · respiración de saxofón',{'prompt':'Jazz, 64 compases, solo piano y saxofón tenor y bajo acústico y batería, a 110 BPM;','seed':42,'expression':False,'rubato':False,'breathing':True})
  self.expression_presets.addItem('Balada piano · rubato suave',{'prompt':'Balada, 32 compases, solo piano, a 75 BPM;','seed':42,'expression':False,'rubato':True})
  row=QHBoxLayout();row.addWidget(QLabel('Expresión'));row.addWidget(self.expression_choice);row.addWidget(self.rubato_choice);row.addWidget(self.dynamic_choice);row.addWidget(self.breath_choice);layout.addLayout(row)
  row=QHBoxLayout();row.addWidget(self.expression_presets);self.load_expression=QPushButton('Cargar');self.load_expression.clicked.connect(self.load_expression_example);row.addWidget(self.load_expression);layout.addLayout(row)
  self.expression_summary=QLabel('');self.expression_summary.setWordWrap(True);layout.addWidget(self.expression_summary)
  self.identity_choice=QComboBox();self.identity_choice.addItem('Identidad anterior','legacy');self.identity_choice.addItem('Identidad reforzada','reinforced')
  self.identity_presets=QComboBox();self.identity_presets.addItem('Ejemplos estilísticos calibrados',None)
  try:
   self.identity_routes=json.loads((H/'intensive_v447_style_identity'/'QA_ROLLOUT_V447.json').read_text())['routes']
   for key,v in self.identity_routes.items():
    if v['status']=='verified':self.identity_presets.addItem(key.replace('|*','').replace('|',' - '),{'prompt':v['prompt'],'seed':v['seed']})
  except (OSError,ValueError,KeyError):self.identity_routes={}
  row=QHBoxLayout();row.addWidget(QLabel('Identidad'));row.addWidget(self.identity_choice);row.addWidget(self.identity_presets);self.load_identity=QPushButton('Cargar');self.load_identity.clicked.connect(self.load_identity_example);row.addWidget(self.load_identity);layout.addLayout(row)
  self.identity_summary=QLabel('');self.identity_summary.setWordWrap(True);layout.addWidget(self.identity_summary)
  self.rock_choice=QComboBox();self.rock_choice.addItem('Rock anterior','legacy');self.rock_choice.addItem('Especialista rítmico','specialist');self.rock_choice.addItem('Especialista ampliado · investigación','expanded')
  self.rock_presets=QComboBox();self.rock_presets.addItem('Ejemplos rock calibrados',None)
  try:
   self.rock_routes=json.loads((H/'intensive_v448_rock_specialists'/'QA_ROLLOUT_V448.json').read_text())['routes']
   for key,v in self.rock_routes.items():
    if v['status']=='verified':self.rock_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed']})
  except (OSError,ValueError,KeyError):self.rock_routes={}
  try:
   self.meter_rock_routes=json.loads((H/'intensive_v449_rock_corpus_expansion'/'QA_ROLLOUT_V449.json').read_text())['routes']
   for key,v in self.meter_rock_routes.items():
    if v['status']=='verified':self.rock_presets.addItem('Ampliado · '+key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'expanded'})
  except (OSError,ValueError,KeyError):self.meter_rock_routes={}
  row=QHBoxLayout();row.addWidget(QLabel('Rock'));row.addWidget(self.rock_choice);row.addWidget(self.rock_presets);self.load_rock=QPushButton('Cargar');self.load_rock.clicked.connect(self.load_rock_example);row.addWidget(self.load_rock);layout.addLayout(row)
  self.rock_summary=QLabel('');self.rock_summary.setWordWrap(True);layout.addWidget(self.rock_summary)
  self.ballad_choice=QComboBox();self.ballad_choice.addItem('Baladas anteriores','legacy');self.ballad_choice.addItem('Especialista de baladas · investigación','specialist')
  self.ballad_presets=QComboBox();self.ballad_presets.addItem('Ejemplos de balada calibrados',None)
  try:
   self.ballad_routes=json.loads((H/'intensive_v451_ballad_evidence'/'QA_ROLLOUT_V451.json').read_text())['routes']
   for key,v in self.ballad_routes.items():
    if v['status']=='verified':self.ballad_presets.addItem(key.replace('general|','General · ').replace('pop|','Pop · ').replace('piano|','Piano · ').replace('rock|','Rock · ').replace('latinas|','Latinas · '),{'prompt':v['prompt'],'seed':v['seed']})
  except (OSError,ValueError,KeyError):self.ballad_routes={}
  row=QHBoxLayout();row.addWidget(QLabel('Baladas'));row.addWidget(self.ballad_choice);row.addWidget(self.ballad_presets);self.load_ballad=QPushButton('Cargar');self.load_ballad.clicked.connect(self.load_ballad_example);row.addWidget(self.load_ballad);layout.addLayout(row)
  self.ballad_summary=QLabel('');self.ballad_summary.setWordWrap(True);layout.addWidget(self.ballad_summary)
  self.jazz_choice=QComboBox()
  for name,k in [('Jazz anterior','legacy'),('Especialista aprendido','specialist'),('Swing','swing'),('Bajo caminante','walking bass'),('Acordes extendidos','acordes extendidos'),('Improvisación','improvisacion'),('Swing + bajo + acordes','swing+walking bass+acordes extendidos')]:self.jazz_choice.addItem(name,k)
  self.jazz_presets=QComboBox();self.jazz_presets.addItem('Ejemplos jazz calibrados',None)
  try:
   self.jazz_routes=json.loads((H/'intensive_v452_jazz_specialist'/'QA_ROLLOUT_V452.json').read_text())['routes']
   for key,v in self.jazz_routes.items():
    if v['status']=='verified':self.jazz_presets.addItem(key.replace('*|','General · ').replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.jazz_routes={}
  self.jazz_presets.addItem('Swing · combo completo',{'prompt':'Jazz, 32 compases, 4/4, en Do mayor, a 116 BPM, solo piano y saxofón tenor y programa GM 33 y batería; protagonista: saxofón tenor;','seed':452,'engine':'swing+walking bass+acordes extendidos'})
  self.jazz_presets.addItem('Improvisación · diálogo',{'prompt':'Jazz, 32 compases, 4/4, en Do mayor, a 116 BPM, solo piano y saxofón tenor y programa GM 33 y batería; protagonista: saxofón tenor; diálogo entre piano y saxofón tenor de 8 compases;','seed':453,'engine':'improvisacion'})
  row=QHBoxLayout();row.addWidget(QLabel('Jazz'));row.addWidget(self.jazz_choice);row.addWidget(self.jazz_presets);self.load_jazz=QPushButton('Cargar');self.load_jazz.clicked.connect(self.load_jazz_example);row.addWidget(self.load_jazz);layout.addLayout(row)
  self.jazz_summary=QLabel('');self.jazz_summary.setWordWrap(True);layout.addWidget(self.jazz_summary)
  self.flamenco_choice=QComboBox()
  for name,k in [('Flamenco anterior','legacy'),('Especialista aprendido','specialist'),('Rasgueos, picados, falsetas y palmas','rasgueos+picados+falsetas+palmas'),('Rasgueos','rasgueos'),('Picados','picados'),('Falsetas y picados','falsetas+picados'),('Palmas','palmas')]:self.flamenco_choice.addItem(name,k)
  self.flamenco_presets=QComboBox();self.flamenco_presets.addItem('Ejemplos flamencos',None)
  try:
   self.flamenco_routes=json.loads((H/'intensive_v453_flamenco_specialist'/'QA_ROLLOUT_V453.json').read_text())['routes']
   for key,v in self.flamenco_routes.items():
    if v['status']=='verified':self.flamenco_presets.addItem(key.replace('*|','General · ').replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.flamenco_routes={}
  from flamenco_catalog import PALOS
  for i,palo in enumerate(PALOS):self.flamenco_presets.addItem(palo+' · compás explícito',{'prompt':'Género: Flamenco; Subgénero: '+palo+'; 16 compases;','seed':453+i,'engine':'rasgueos+picados+falsetas+palmas'})
  row=QHBoxLayout();row.addWidget(QLabel('Flamenco'));row.addWidget(self.flamenco_choice);row.addWidget(self.flamenco_presets);self.load_flamenco=QPushButton('Cargar');self.load_flamenco.clicked.connect(self.load_flamenco_example);row.addWidget(self.load_flamenco);layout.addLayout(row)
  self.flamenco_summary=QLabel('');self.flamenco_summary.setWordWrap(True);layout.addWidget(self.flamenco_summary)
  self.blues_choice=QComboBox()
  for name,k in [('Blues anterior','legacy'),('Especialista aprendido','specialist'),('Doce compases + shuffle + fraseo','doce compases+shuffle+fraseo'),('Shuffle + bending','doce compases+shuffle+fraseo+bending'),('Blues menor','doce compases+blues menor+shuffle+fraseo'),('Cambio rápido','doce compases+cambio rapido+shuffle+fraseo'),('Blues recto','doce compases+fraseo'),('Blues recto + bending','doce compases+fraseo+bending')]:self.blues_choice.addItem(name,k)
  self.blues_presets=QComboBox();self.blues_presets.addItem('Ejemplos blues',None)
  try:
   self.blues_routes=json.loads((H/'intensive_v454_blues_specialist'/'QA_ROLLOUT_V454.json').read_text())['routes']
   for key,v in self.blues_routes.items():
    if v['status']=='verified':self.blues_presets.addItem(key.replace('*|','General · ').replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.blues_routes={}
  for name,prompt,seed,eng in [('Eléctrico · shuffle','Blues eléctrico, 36 compases, a 96 BPM, en La;',454,'doce compases+shuffle+fraseo+bending'),('Acústico · menor','Blues acústico, 24 compases, en Mi menor, solo guitarra acústica;',455,'doce compases+blues menor+shuffle+fraseo'),('Piano · cambio rápido','Blues, 24 compases, solo piano;',456,'doce compases+cambio rapido+shuffle+fraseo'),('Armónica · shuffle','Blues, 36 compases, solo armónica y guitarra limpia y bajo eléctrico y batería; protagonista: armónica;',457,'doce compases+shuffle+fraseo+bending'),('Blues rock · recto','Blues rock, 36 compases, a 112 BPM;',458,'doce compases+fraseo+bending')]:self.blues_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Blues'));row.addWidget(self.blues_choice);row.addWidget(self.blues_presets);self.load_blues=QPushButton('Cargar');self.load_blues.clicked.connect(self.load_blues_example);row.addWidget(self.load_blues);layout.addLayout(row)
  self.blues_summary=QLabel('');self.blues_summary.setWordWrap(True);layout.addWidget(self.blues_summary)
  self.groove_choice=QComboBox()
  for name,k in [('Motor anterior','legacy'),('Fraseo aprendido','specialist'),('Groove rítmico aprendido','joint'),('Funk slap y metales','sincopas+slap+guitarra ritmica+metales+groove coordinado'),('Banda y metales','sincopas+guitarra ritmica+metales+groove coordinado'),('Groove sin metales','sincopas+guitarra ritmica+groove coordinado')]:self.groove_choice.addItem(name,k)
  self.groove_presets=QComboBox();self.groove_presets.addItem('Ejemplos funk y soul',None)
  self.groove_routes={};self.groove_joint_routes={}
  for f,k,prefix in [('QA_ROLLOUT_V455.json','specialist','Fraseo'),('QA_ROLLOUT_JOINT_V455.json','joint','Groove')]:
   try:
    rr=json.loads((H/'intensive_v455_funk_soul'/f).read_text())['routes']
    if k=='joint':self.groove_joint_routes=rr
    else:self.groove_routes=rr
    for key,v in rr.items():
     if v['status']=='verified':self.groove_presets.addItem(prefix+' · '+key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':k})
   except (OSError,ValueError,KeyError):pass
  for name,prompt,seed,eng in [('Funk · slap y metales','Funk, 32 compases;',455,'sincopas+slap+guitarra ritmica+metales+groove coordinado'),('Soul · banda y metales','Soul, 32 compases;',456,'sincopas+guitarra ritmica+metales+groove coordinado'),('Motown · banda','Motown, 32 compases, a 112 BPM;',457,'sincopas+guitarra ritmica+metales+groove coordinado'),('Funk · sin slap','Funk, 32 compases;',458,'sincopas+guitarra ritmica+groove coordinado')]:self.groove_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Funk/Soul'));row.addWidget(self.groove_choice);row.addWidget(self.groove_presets);self.load_groove=QPushButton('Cargar');self.load_groove.clicked.connect(self.load_groove_example);row.addWidget(self.load_groove);layout.addLayout(row)
  self.groove_summary=QLabel('');self.groove_summary.setWordWrap(True);layout.addWidget(self.groove_summary)
  self.roots_choice=QComboBox()
  for name,k in [('Motor anterior','legacy'),('Fraseo aprendido','specialist'),('Fingerpicking y bajo alterno','fingerpicking+bajo alterno'),('Country eléctrico','chicken picking+bajo alterno+violin'),('Banjo, mandolina y violín','fingerpicking+bajo alterno+banjo+mandolina+violin'),('Folk celta acústico','fingerpicking+bajo alterno+mandolina+violin')]:self.roots_choice.addItem(name,k)
  self.roots_presets=QComboBox();self.roots_presets.addItem('Ejemplos country y folk',None)
  try:
   self.roots_routes=json.loads((H/'intensive_v456_country_folk'/'QA_ROLLOUT_V456.json').read_text())['routes']
   for key,v in self.roots_routes.items():
    if v['status']=='verified':self.roots_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.roots_routes={}
  for name,prompt,seed,eng in [('Country · fingerpicking','Country, 32 compases;',456,'fingerpicking+bajo alterno+banjo+mandolina+violin'),('Country · chicken picking','Country, 32 compases;',457,'chicken picking+bajo alterno+violin'),('Folk · vals','Folk, 32 compases, 3/4;',458,'fingerpicking+bajo alterno+violin'),('Folk · celta','Folk celta, 32 compases, 6/8;',459,'fingerpicking+bajo alterno+mandolina+violin'),('Bluegrass · acústico','Bluegrass, 32 compases;',460,'fingerpicking+bajo alterno+banjo+mandolina+violin')]:self.roots_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  self.roots_choice.addItem('Fingerpicking y violín','fingerpicking+bajo alterno+violin')
  row=QHBoxLayout();row.addWidget(QLabel('Country/Folk'));row.addWidget(self.roots_choice);row.addWidget(self.roots_presets);self.load_roots=QPushButton('Cargar');self.load_roots.clicked.connect(self.load_roots_example);row.addWidget(self.load_roots);layout.addLayout(row)
  self.roots_summary=QLabel('');self.roots_summary.setWordWrap(True);layout.addWidget(self.roots_summary)
  self.afrocuban_choice=QComboBox()
  for name,k in [('Motor anterior / estilo explícito','legacy'),('Fraseo de salsa aprendido','specialist'),('Salsa clave 3-2','clave 3-2+tumbao+montuno+congas+bongos+timbales+metales'),('Salsa clave 2-3','clave 2-3+tumbao+montuno+congas+bongos+timbales+metales')]:self.afrocuban_choice.addItem(name,k)
  self.afrocuban_presets=QComboBox();self.afrocuban_presets.addItem('Ejemplos afrocubanos',None)
  try:
   self.afrocuban_routes=json.loads((H/'intensive_v457_afrocuban'/'QA_ROLLOUT_V457.json').read_text())['routes']
   for key,v in self.afrocuban_routes.items():
    if v['status']=='verified':self.afrocuban_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.afrocuban_routes={}
  for name,prompt,seed,eng in [('Salsa · clave 3-2','Salsa, 32 compases, a 168 BPM;',457,'clave 3-2+tumbao+montuno+congas+bongos+timbales+metales'),('Salsa · clave 2-3','Salsa, 32 compases, a 168 BPM;',457,'clave 2-3+tumbao+montuno+congas+bongos+timbales+metales'),('Mambo · patrón explícito','Mambo, 32 compases',458,'legacy'),('Son cubano · patrón explícito','Son cubano, 32 compases',459,'legacy'),('Cha-cha-chá · patrón explícito','Cha-cha-chá, 32 compases',460,'legacy')]:self.afrocuban_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Afrocubano'));row.addWidget(self.afrocuban_choice);row.addWidget(self.afrocuban_presets);self.load_afrocuban=QPushButton('Cargar');self.load_afrocuban.clicked.connect(self.load_afrocuban_example);row.addWidget(self.load_afrocuban);layout.addLayout(row)
  self.afrocuban_summary=QLabel('');self.afrocuban_summary.setWordWrap(True);layout.addWidget(self.afrocuban_summary)
  self.tropical_choice=QComboBox()
  for name,k in [('Motor anterior / estilo explícito','legacy'),('Fraseo aprendido','specialist'),('Patrón tropical','patron'),('Bachata · derecho','derecho'),('Bachata · majao','majao'),('Bachata · mambo','mambo'),('Bachata · tres secciones','secciones bachata')]:self.tropical_choice.addItem(name,k)
  self.tropical_presets=QComboBox();self.tropical_presets.addItem('Ejemplos tropicales',None)
  try:
   self.tropical_routes=json.loads((H/'intensive_v458_tropical'/'QA_ROLLOUT_V458.json').read_text())['routes']
   for key,v in self.tropical_routes.items():
    if v['status']=='verified':self.tropical_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.tropical_routes={}
  for i,(name,eng) in enumerate([('Merengue típico','legacy'),('Merengue de orquesta','legacy'),('Bachata tradicional','secciones bachata'),('Bachata moderna','mambo'),('Cumbia colombiana tradicional','legacy'),('Cumbia peruana','patron'),('Cumbia argentina','patron'),('Cumbia mexicana','patron'),('Cumbia villera','patron'),('Cumbia amazónica','patron')]):self.tropical_presets.addItem(name+' · patrón explícito',{'prompt':name+', 32 compases','seed':458+i,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Tropical'));row.addWidget(self.tropical_choice);row.addWidget(self.tropical_presets);self.load_tropical=QPushButton('Cargar');self.load_tropical.clicked.connect(self.load_tropical_example);row.addWidget(self.load_tropical);layout.addLayout(row)
  self.tropical_summary=QLabel('');self.tropical_summary.setWordWrap(True);layout.addWidget(self.tropical_summary)
  self.brazil_choice=QComboBox()
  for name,k in [('Motor anterior / estilo explícito','legacy'),('Fraseo aprendido','specialist'),('Patrón de acompañamiento','patron'),('Armonía extendida','armonia extendida'),('Bolero · tresillo','tresillo'),('Bolero · cinquillo','cinquillo')]:self.brazil_choice.addItem(name,k)
  self.brazil_presets=QComboBox();self.brazil_presets.addItem('Ejemplos bolero / Brasil',None)
  try:
   self.brazil_routes=json.loads((H/'intensive_v459_bolero_brazil'/'QA_ROLLOUT_V459.json').read_text())['routes']
   for key,v in self.brazil_routes.items():
    if v['status']=='verified':self.brazil_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.brazil_routes={}
  for name,prompt,seed,eng in [('Bolero · tresillo','Bolero cubano, 32 compases, a 82 BPM;',459,'tresillo'),('Bolero · cinquillo','Bolero, 32 compases, a 76 BPM;',460,'cinquillo'),('Bolero · trío','Bolero de trío, 32 compases',461,'legacy'),('Bossa · acústica','Bossa nova acústica, 32 compases, en Do mayor',462,'legacy'),('Bossa · menor','Bossa nova, 32 compases, en La menor;',463,'armonia extendida'),('Bossa · conjunto','Bossa nova, 32 compases, 4/4, en Fa mayor;',464,'armonia extendida'),('Samba · instrumental','Samba instrumental, 32 compases, en Re mayor',465,'legacy'),('Samba · armonía extendida','Samba, 32 compases, 4/4, en Sol mayor;',466,'armonia extendida')]:self.brazil_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Bolero / Brasil'));row.addWidget(self.brazil_choice);row.addWidget(self.brazil_presets);self.load_brazil=QPushButton('Cargar');self.load_brazil.clicked.connect(self.load_brazil_example);row.addWidget(self.load_brazil);layout.addLayout(row)
  self.brazil_summary=QLabel('');self.brazil_summary.setWordWrap(True);layout.addWidget(self.brazil_summary)
  self.tango_choice=QComboBox()
  for name,k in [('Motor anterior / estilo explícito','legacy'),('Fraseo aprendido','specialist'),('Marcato y arrastres','marcato+arrastre+fraseo'),('Síncopa y arrastres','sincopa+arrastre+fraseo'),('Alternancia tango','marcato+sincopa+arrastre+fraseo'),('Milonga · habanera','habanera+fraseo'),('Milonga · arrastres','habanera+arrastre+fraseo')]:self.tango_choice.addItem(name,k)
  self.tango_presets=QComboBox();self.tango_presets.addItem('Ejemplos rioplatenses',None)
  try:
   self.tango_routes=json.loads((H/'intensive_v460_rioplatense'/'QA_ROLLOUT_V460.json').read_text())['routes']
   for key,v in self.tango_routes.items():
    if v['status']=='verified':self.tango_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.tango_routes={}
  for name,prompt,seed,eng in [('Tango · orquesta','Tango de orquesta, 32 compases, en La menor',460,'legacy'),('Tango · marcato','Tango, 32 compases, en Do mayor;',461,'marcato+arrastre+fraseo'),('Tango · síncopa','Tango, 32 compases, 2/4, en Re menor;',462,'sincopa+arrastre+fraseo'),('Milonga · habanera','Milonga rioplatense, 32 compases, en Mi menor',463,'legacy'),('Vals criollo','Vals criollo, 32 compases, en Fa mayor',464,'legacy'),('Milonga · arrastres','Milonga argentina, 32 compases;',465,'habanera+arrastre+fraseo')]:self.tango_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Rioplatense'));row.addWidget(self.tango_choice);row.addWidget(self.tango_presets);self.load_tango=QPushButton('Cargar');self.load_tango.clicked.connect(self.load_tango_example);row.addWidget(self.load_tango);layout.addLayout(row)
  self.tango_summary=QLabel('');self.tango_summary.setWordWrap(True);layout.addWidget(self.tango_summary)
  self.reggae_choice=QComboBox()
  for name,k in [('Motor anterior','legacy'),('Fraseo aprendido','specialist'),('One drop · skank y bubble','one drop+skank+bubble'),('Rockers','rockers+skank'),('Steppers','steppers+skank+bubble'),('Ska · contratiempo','ska+skank'),('Dub · espacios y eco MIDI','one drop+skank+bubble+espacios dub+eco midi')]:self.reggae_choice.addItem(name,k)
  self.reggae_presets=QComboBox();self.reggae_presets.addItem('Ejemplos jamaicanos',None)
  try:
   self.reggae_routes=json.loads((H/'intensive_v461_reggae'/'QA_ROLLOUT_V461.json').read_text())['routes']
   for key,v in self.reggae_routes.items():
    if v['status']=='verified':self.reggae_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.reggae_routes={}
  for name,prompt,seed,eng in [('Reggae · one drop','Reggae, 32 compases;',461,'one drop+skank+bubble'),('Reggae · rockers','Reggae, 32 compases;',462,'rockers+skank'),('Reggae · steppers','Reggae, 32 compases;',463,'steppers+skank+bubble'),('Ska · metales','Ska, 32 compases;',464,'ska+skank'),('Dub · espacios','Dub, 32 compases;',465,'one drop+skank+bubble+espacios dub+eco midi'),('Roots reggae · patrón','Roots reggae, 32 compases;',466,'one drop+skank+bubble')]:self.reggae_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Reggae / Ska / Dub'));row.addWidget(self.reggae_choice);row.addWidget(self.reggae_presets);self.load_reggae=QPushButton('Cargar');self.load_reggae.clicked.connect(self.load_reggae_example);row.addWidget(self.load_reggae);layout.addLayout(row)
  self.reggae_summary=QLabel('');self.reggae_summary.setWordWrap(True);layout.addWidget(self.reggae_summary)
  self.electronic_choice=QComboBox()
  for name,k in [('Motor anterior','legacy'),('Fraseo aprendido','specialist'),('Estructura + arpegios + automatización','estructura+arpegiador+automatizacion'),('Secuenciación continua','arpegiador+automatizacion'),('Techno · bajo sincopado','estructura+arpegiador+automatizacion+bajo sincopado'),('Ambient · pulso ligero','estructura+arpegiador+automatizacion+pulso ambiental')]:self.electronic_choice.addItem(name,k)
  self.electronic_presets=QComboBox();self.electronic_presets.addItem('Ejemplos electrónicos',None)
  try:
   self.electronic_routes=json.loads((H/'intensive_v462_electronic'/'QA_ROLLOUT_V462.json').read_text())['routes']
   for key,v in self.electronic_routes.items():
    if v['status']=='verified':self.electronic_presets.addItem(key.replace('|',' · '),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.electronic_routes={}
  for name,prompt,seed,eng in [('House · estructura','House, 64 compases;',462,'estructura+arpegiador+automatizacion'),('Techno · estructura','Techno, 64 compases;',463,'estructura+arpegiador+automatizacion+bajo sincopado'),('Trance · estructura','Trance, 64 compases;',464,'estructura+arpegiador+automatizacion'),('Ambient · sin batería','Ambient, 32 compases;',465,'estructura+arpegiador+automatizacion'),('Drum and bass · estructura','Drum and bass, 64 compases;',466,'estructura+arpegiador+automatizacion'),('Ambient · pulso','Ambient, 32 compases;',467,'estructura+arpegiador+automatizacion+pulso ambiental'),('House · continuo','House, 16 compases;',468,'arpegiador+automatizacion')]:self.electronic_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  row=QHBoxLayout();row.addWidget(QLabel('Electrónica / Ambient'));row.addWidget(self.electronic_choice);row.addWidget(self.electronic_presets);self.load_electronic=QPushButton('Cargar');self.load_electronic.clicked.connect(self.load_electronic_example);row.addWidget(self.load_electronic);layout.addLayout(row)
  self.electronic_summary=QLabel('');self.electronic_summary.setWordWrap(True);layout.addWidget(self.electronic_summary)
  self.urban_choice=QComboBox()
  for name,k in [('Motor anterior','legacy'),('Fraseo aprendido','specialist'),('Boom bap · swing','estructura+boom bap+swing'),('Rap instrumental','estructura+boom bap'),('Trap · 808 y redobles','estructura+medio tiempo+redobles+bajo 808+deslizamientos'),('Reguetón · dembow','estructura+dembow+bajo 808'),('Trap continuo','medio tiempo+redobles+bajo 808+deslizamientos'),('Boom bap continuo','boom bap+swing')]:self.urban_choice.addItem(name,k)
  self.urban_presets=QComboBox();self.urban_presets.addItem('Ejemplos urbanos',None)
  try:
   self.urban_routes=json.loads((H/'intensive_v463_urban'/'QA_ROLLOUT_V463.json').read_text())['routes']
   self.urban_routes.update({k:v for k,v in json.loads((P/'QA_CURATED_ROLLOUT_V465.json').read_text())['routes'].items() if v.get('release_approved')})
   for key,v in self.urban_routes.items():
    if v['status']=='verified':self.urban_presets.addItem((key.replace('|',' · ')+(' · dinámica V465' if v.get('anchor_sha') else '')),{'prompt':v['prompt'],'seed':v['seed'],'engine':'specialist'})
  except (OSError,ValueError,KeyError):self.urban_routes={}
  for name,prompt,seed,eng in [('Hip hop · boom bap','Hip hop, 64 compases;',463,'estructura+boom bap+swing'),('Rap · instrumental','Rap, 32 compases;',464,'estructura+boom bap'),('Trap · 808','Trap, 64 compases;',465,'estructura+medio tiempo+redobles+bajo 808+deslizamientos'),('Reguetón · dembow','Reguetón, 64 compases;',466,'estructura+dembow+bajo 808'),('Trap · continuo','Trap, 32 compases;',467,'medio tiempo+redobles+bajo 808+deslizamientos'),('Boom bap · continuo','Boom bap, 16 compases;',468,'boom bap+swing')]:self.urban_presets.addItem(name,{'prompt':prompt,'seed':seed,'engine':eng})
  self.urban_presets.addItem('Trap · 808 propio y voz guía',{'prompt':'Trap, 16 compases, en La menor; voz guía: Sigue el pulso | Marca tu camino | Cada paso cuenta | Siente el ritmo;','seed':464,'engine':'estructura+medio tiempo+redobles+bajo 808+deslizamientos'})
  self.urban_presets.addItem('Reguetón · canto afinado',{'prompt':'Reguetón, 32 compases, en La menor; voz interpretada: canto; letra vocal: Sue-na el com-pás | La no-che bri-lla | Si-gue tu ca-mi-no | Can-ta con el mar;','seed':465,'engine':'estructura+dembow+bajo 808'})
  self.urban_presets.addItem('Trap · rap sincronizado',{'prompt':'Trap, 32 compases, en Re menor; voz interpretada: rap; letra vocal: Sigue tu ritmo | Marca tu paso | Todo tiene sentido | No pierdas el compás;','seed':465,'engine':'estructura+medio tiempo+redobles+bajo 808+deslizamientos'})
  row=QHBoxLayout();row.addWidget(QLabel('Hip hop / Rap / Trap / Reguetón'));row.addWidget(self.urban_choice);row.addWidget(self.urban_presets);self.load_urban=QPushButton('Cargar');self.load_urban.clicked.connect(self.load_urban_example);row.addWidget(self.load_urban);layout.addLayout(row)
  self.urban_summary=QLabel('');self.urban_summary.setWordWrap(True);layout.addWidget(self.urban_summary)
  self.joint_presets=QComboBox();self.joint_presets.addItem('Selecciona una combinación',None)
  try:
   for key,v in json.loads((H/'intensive_v443_joint_director'/'QA_ROLLOUT_V443.json').read_text())['routes'].items():
    if v['status']=='verified':self.joint_presets.addItem(v['name'],{'prompt':v['prompt'],'seed':443 if v.get('extra') else 1771})
  except (OSError,ValueError,KeyError):pass
  row=QHBoxLayout();row.addWidget(QLabel('Combinaciones'));row.addWidget(self.joint_presets);self.load_joint=QPushButton('Cargar ejemplo validado');self.load_joint.clicked.connect(self.load_joint_example);row.addWidget(self.load_joint);layout.addLayout(row)
  self.evolution_mode=QComboBox()
  for label,key in [('Nueva canción','new'),('Variar MIDI seleccionado','variation'),('Continuar MIDI seleccionado','continue'),('Repetir semilla exacta','repeat')]:self.evolution_mode.addItem(label,key)
  self.evolution_info=QLabel('Nueva canción: la misma semilla admite realizaciones diferentes.');self.evolution_info.setWordWrap(True)
  self.evolution_mode.currentIndexChanged.connect(lambda _:self.refresh_evolution_hint())
  self.history_table.itemSelectionChanged.connect(self.refresh_evolution_hint)
  row=QHBoxLayout();row.addWidget(self.evolution_mode);row.addWidget(self.evolution_info);layout.addLayout(row)
  row=QHBoxLayout();row.addWidget(QLabel('Semilla'));self.seed=QSpinBox();self.seed.setRange(0,2147483647);self.seed.setValue(42);row.addWidget(self.seed);self.vary_seed=QCheckBox("Semilla automática");self.vary_seed.setChecked(True);self.vary_seed.setToolTip("Marcado: elige otra semilla. Desmarcado: conserva la semilla base; Nueva canción todavía crea variantes. Usa Repetir semilla exacta para reproducir.");self.seed.setToolTip("Semilla base. Cambios cercanos producen variaciones moderadas; cambios lejanos amplían la variación.");self.seed.setReadOnly(True);self.vary_seed.toggled.connect(self.seed.setReadOnly);row.addWidget(self.vary_seed);row.addStretch();layout.addLayout(row)
  row=QHBoxLayout();self.generate=QPushButton('Generar composición');self.generate.clicked.connect(self.begin);row.addWidget(self.generate);self.cancel=QPushButton('Cancelar');self.cancel.setEnabled(False);self.cancel.clicked.connect(self.stop);row.addWidget(self.cancel);self.learn=QPushButton('Revisar aprendizaje (motor libre)');self.learn.clicked.connect(self.begin_learning);row.addWidget(self.learn);layout.addLayout(row)
  from arrangement_structure_ui import edit_free_structure
  self.free_structure=QPushButton('Estructura y compases…');self.free_structure.clicked.connect(lambda:edit_free_structure(self));layout.addWidget(self.free_structure)
  self.status=QLabel('Motor preparado para iniciar.');self.status.setWordWrap(True);layout.addWidget(self.status)
  self.open_midi=QPushButton('Abrir MIDI seleccionado en Piano Roll');self.open_midi.setEnabled(False);self.open_midi.clicked.connect(self.import_result);layout.addWidget(self.open_midi)
  self.open_audio=QPushButton('Añadir al Piano Roll');self.open_audio.setEnabled(False);self.open_audio.clicked.connect(self.append_result);layout.addWidget(self.open_audio)
  audio_row=QHBoxLayout()
  self.extra_audio={}
  for k,label in [('bass_wav','Escuchar 808 aislado'),('voice_wav','Escuchar voz guía'),('voice_mix','Escuchar mezcla vocal'),('voice_midi','Abrir melodía vocal MIDI')]:
   btn=QPushButton(label);btn.setEnabled(False);btn.clicked.connect(lambda _,key=k:self.play_kind(key));audio_row.addWidget(btn);self.extra_audio[k]=btn
  layout.addLayout(audio_row)
  self.rating_comment=QPlainTextEdit();self.rating_comment.setPlaceholderText('Observaciones sobre la composición escuchada (opcional al aprobar o rechazar)');self.rating_comment.setMaximumHeight(65);layout.addWidget(self.rating_comment)
  row=QHBoxLayout();self.rate_buttons=[]
  for label,verdict in [('Aprobar muestra','approve'),('Rechazar muestra','reject'),('Guardar observación','review')]:
   btn=QPushButton(label);btn.clicked.connect(lambda checked=False,v=verdict:self.rate_sample(v));row.addWidget(btn);self.rate_buttons.append(btn)
  layout.addLayout(row)
  row=QHBoxLayout();self.promote_button=QPushButton('Aprobar candidato de preferencias');self.promote_button.clicked.connect(self.promote_candidate);row.addWidget(self.promote_button)
  self.rollback_button=QPushButton('Recuperar preferencias anteriores');self.rollback_button.clicked.connect(self.rollback_candidate);row.addWidget(self.rollback_button);layout.addLayout(row)
  self.memory_summary=QLabel('Memoria: pendiente de consulta.');self.memory_summary.setWordWrap(True);layout.addWidget(self.memory_summary);layout.addWidget(self.history_panel,1);layout.addStretch()
  self.process=QProcess(self);self.process.readyReadStandardOutput.connect(self.read);self.process.readyReadStandardError.connect(self.read_error);self.process.finished.connect(self.finished);self.process.errorOccurred.connect(self.error)
  self.monitor=QTimer(self);self.monitor.setInterval(500);self.monitor.timeout.connect(self.check)
  self.idle=QTimer(self);self.idle.setInterval(3000);self.idle.timeout.connect(self.idle_cycle);self.idle.start()
  self.session=None;self.closing=False;self.forced_stops=0
  try:
   workspace=pathlib.Path(os.environ['STEMMIDI_WORKSPACE']).resolve()
   self.session=Session(workspace/'director_session_v430')
   d=self.session.data
   if d['draft']:
    restored=dict(d['draft'])
    if restored.get('engine')=='legacy':restored['engine']='catalog'
    if restored.get('prompt','').strip()=='32 compases, a 100 BPM':restored['prompt']='Pop, 32 compases, a 100 BPM'
    self.restore_draft(restored)
   if d['last'] and d.get('result_valid',d['status']=='completed') and d['status']!='interrupted':
    try:
     for kind in ('midi','wav','result')+tuple(k for k in ('bass_wav','voice_wav','voice_mix','voice_midi') if k in d['last']):checked_artifact(d['last'],kind)
     self.answer=d['last']
    except (OSError,ValueError,TypeError,KeyError):self.status.setText('Resultado anterior ausente o alterado.');self.answer=None
   if d['status']=='interrupted':self.status.setText('Sesión recuperada. La operación interrumpida no se reanuda automáticamente.')
   elif d['status']=='corrupt':self.status.setText('Sesión dañada; no se ha importado ningún resultado.')
   elif self.answer:self.status.setText('Resultado anterior recuperado. Abrir MIDI es una acción explícita.')
   elif d['last']:self.status.setText('La última generación no produjo un resultado válido. El archivo anterior se conserva, pero no se presenta como nuevo.')
   self.init_library(workspace,d['last']);self.busy(False)
  except (OSError,ValueError,RuntimeError,KeyError):
   self.status.setText('No se puede abrir el registro de sesión; director deshabilitado.');self.busy(False);self.generate.setEnabled(False);self.learn.setEnabled(False)
  self.draft_timer=QTimer(self);self.draft_timer.setSingleShot(True);self.draft_timer.setInterval(250);self.draft_timer.timeout.connect(self.save_draft)
  self.vary_seed.toggled.connect(lambda _:self.draft_timer.start());self.prompt.textChanged.connect(self.draft_timer.start);self.seed.valueChanged.connect(lambda _:self.draft_timer.start());self.catalog_genre.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.catalog_style.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.engine_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.fusion_genre.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.fusion_style.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.fusion_share.valueChanged.connect(lambda _:self.draft_timer.start());self.critique_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.planning_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.melodic_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.tension_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.expression_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.rubato_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.dynamic_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.breath_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.identity_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.rock_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.ballad_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.jazz_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.flamenco_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.blues_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.groove_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.roots_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.afrocuban_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.tropical_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.brazil_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.tango_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.reggae_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.electronic_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start());self.urban_choice.currentIndexChanged.connect(lambda _:self.draft_timer.start())
 def restore_draft(self,draft):
  self.catalog_genre.setCurrentIndex(0);self.fusion_genre.setCurrentIndex(0);self.fusion_share.setValue(50)
  import re
  p=draft['prompt'];f=re.match(r'^Fusión A: ([^;]+); Subgénero A: ([^;]+); Fusión B: ([^;]+); Subgénero B: ([^;]+); Fusión avanzada: (\d+)/(\d+); ',p)
  if f:
   self.catalog_genre.setCurrentIndex(max(0,self.catalog_genre.findData(f[1])));self.catalog_style.setCurrentIndex(max(0,self.catalog_style.findData(f[2])))
   self.fusion_genre.setCurrentIndex(max(0,self.fusion_genre.findData(f[3])));self.fusion_style.setCurrentIndex(max(0,self.fusion_style.findData(f[4])))
   self.fusion_share.setValue(int(f[5]));p=p[f.end():]
  h=re.match(r'^Género: ([^;]+); Subgénero: ([^;]+); ',p)
  if h:
   i=self.catalog_genre.findData(h[1]);self.catalog_genre.setCurrentIndex(max(0,i));j=self.catalog_style.findData(h[2]);self.catalog_style.setCurrentIndex(max(0,j));p=p[h.end():]
  self.critique_choice.setCurrentIndex(max(0,self.critique_choice.findData(draft.get('critique','evaluar'))))
  self.planning_choice.setCurrentIndex(max(0,self.planning_choice.findData(draft.get('planning','legacy'))))
  self.melodic_choice.setCurrentIndex(max(0,self.melodic_choice.findData(draft.get('melodic','legacy'))))
  self.tension_choice.setCurrentIndex(max(0,self.tension_choice.findData(draft.get('tension','legacy'))))
  self.expression_choice.setCurrentIndex(max(0,self.expression_choice.findData(draft.get('expression','legacy'))))
  self.rubato_choice.setCurrentIndex(max(0,self.rubato_choice.findData(draft.get('rubato','legacy'))))
  self.dynamic_choice.setCurrentIndex(max(0,self.dynamic_choice.findData(draft.get('dynamics','legacy'))))
  self.breath_choice.setCurrentIndex(max(0,self.breath_choice.findData(draft.get('breathing','legacy'))))
  self.identity_choice.setCurrentIndex(max(0,self.identity_choice.findData(draft.get('identity','legacy'))))
  def restore_specialist(combo,value):
   idx=combo.findData(value)
   if idx<0 and isinstance(value,str) and '+' in value:
    known={term for i in range(combo.count()) if isinstance(combo.itemData(i),str) for term in combo.itemData(i).split('+')}
    if set(value.split('+'))<=known:
     combo.addItem('Recursos combinados: '+value.replace('+',' · '),value);idx=combo.count()-1
   combo.setCurrentIndex(max(0,idx))
  restore_specialist(self.rock_choice,draft.get('rock','legacy'))
  restore_specialist(self.ballad_choice,draft.get('ballad','legacy'))
  restore_specialist(self.jazz_choice,draft.get('jazz','legacy'))
  restore_specialist(self.flamenco_choice,draft.get('flamenco','legacy'))
  restore_specialist(self.blues_choice,draft.get('blues','legacy'))
  restore_specialist(self.groove_choice,draft.get('groove','legacy'))
  restore_specialist(self.roots_choice,draft.get('roots','legacy'))
  restore_specialist(self.afrocuban_choice,draft.get('afrocuban','legacy'))
  restore_specialist(self.tropical_choice,draft.get('tropical','legacy'))
  restore_specialist(self.brazil_choice,draft.get('brazil','legacy'))
  restore_specialist(self.tango_choice,draft.get('tango','legacy'))
  restore_specialist(self.reggae_choice,draft.get('reggae','legacy'))
  restore_specialist(self.electronic_choice,draft.get('electronic','legacy'))
  restore_specialist(self.urban_choice,draft.get('urban','legacy'))
  self.prompt.setPlainText(draft.get('editor_prompt',p));self.seed.setValue(draft['seed']);self.vary_seed.setChecked(draft.get('vary_seed',True));self.engine_choice.setCurrentIndex(max(0,self.engine_choice.findData(draft.get('engine','catalog'))))
  self._restored_specialist_state=draft
  if hasattr(self,'specialist_controller'):self.specialist_controller.restore(draft)
  if hasattr(self,'prompt_sync'):self.prompt_sync.restore(draft)
 def load_urban_example(self):
  v=self.urban_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('urban',v)
 def load_electronic_example(self):
  v=self.electronic_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('electronic',v)
 def load_reggae_example(self):
  v=self.reggae_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('reggae',v)
 def load_tango_example(self):
  v=self.tango_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('tango',v)
 def load_brazil_example(self):
  v=self.brazil_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('brazil',v)
 def load_tropical_example(self):
  v=self.tropical_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('tropical',v)
 def load_afrocuban_example(self):
  v=self.afrocuban_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('afrocuban',v)
 def load_roots_example(self):
  v=self.roots_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('roots',v)
 def load_groove_example(self):
  v=self.groove_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('groove',v)
 def load_blues_example(self):
  v=self.blues_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('blues',v)
 def load_flamenco_example(self):
  v=self.flamenco_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('flamenco',v)
 def load_jazz_example(self):
  v=self.jazz_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('jazz',v)
 def load_ballad_example(self):
  v=self.ballad_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('ballad',v)
 def load_rock_example(self):
  v=self.rock_presets.currentData()
  if v and not self.job and hasattr(self,'specialist_controller'):self.specialist_controller.load_example('rock',v)
 def load_identity_example(self):
  self.prompt_sync.load_example('identity')
 def load_expression_example(self):
  self.prompt_sync.load_example('expression')
 def load_tension_example(self):
  self.prompt_sync.load_example('tension')
 def load_melodic_example(self):
  self.prompt_sync.load_example('melodic')
 def load_joint_example(self):
  data=self.joint_presets.currentData()
  if not data or self.job:return
  if self.prompt.toPlainText().strip() and QMessageBox.question(self,'Cargar ejemplo completo','Este ejemplo validado reemplaza el prompt y los ajustes actuales. ¿Cargarlo?')!=QMessageBox.StandardButton.Yes:return
  if hasattr(self,'specialist_controller'):
   self.specialist_controller.overrides.clear();self.specialist_controller.loaded_examples=False
  self.breath_choice.setCurrentIndex(0);self.dynamic_choice.setCurrentIndex(0);self.expression_choice.setCurrentIndex(0);self.rubato_choice.setCurrentIndex(0);self.identity_choice.setCurrentIndex(0);self.urban_choice.setCurrentIndex(0);self.electronic_choice.setCurrentIndex(0);self.reggae_choice.setCurrentIndex(0);self.tango_choice.setCurrentIndex(0);self.brazil_choice.setCurrentIndex(0);self.tropical_choice.setCurrentIndex(0);self.afrocuban_choice.setCurrentIndex(0);self.roots_choice.setCurrentIndex(0);self.groove_choice.setCurrentIndex(0);self.blues_choice.setCurrentIndex(0);self.flamenco_choice.setCurrentIndex(0);self.jazz_choice.setCurrentIndex(0);self.ballad_choice.setCurrentIndex(0);self.rock_choice.setCurrentIndex(0);self.catalog_genre.setCurrentIndex(0);self.fusion_genre.setCurrentIndex(0);self.engine_choice.setCurrentIndex(0)
  self.tension_choice.setCurrentIndex(0);self.melodic_choice.setCurrentIndex(0);self.planning_choice.setCurrentIndex(self.planning_choice.findData('global'));self.seed.setValue(data['seed']);self.prompt.setPlainText(data['prompt'])
  if hasattr(self,'prompt_sync'):self.prompt_sync.from_text(preset=True);self.prompt_sync.capture()
  self.status.setText('Ejemplo cargado. Pulsa Generar composición para escucharlo.')
 def refresh_catalog(self,*args):
  from catalog_router import CAT
  g=self.catalog_genre.currentData();self.catalog_style.blockSignals(True);self.catalog_style.clear();self.catalog_style.addItem('General',None)
  if g:
   for st in sorted(CAT[g],key=str.casefold):
    if st!='General':self.catalog_style.addItem(st,st)
  self.catalog_style.blockSignals(False);self.catalog_style.setEnabled(bool(g));self.catalog_status()
 def refresh_fusion(self,*args):
  from catalog_router import CAT
  g=self.fusion_genre.currentData();self.fusion_style.blockSignals(True);self.fusion_style.clear();self.fusion_style.addItem('General',None)
  if g:
   for st in sorted(CAT[g],key=str.casefold):
    if st!='General':self.fusion_style.addItem(st,st)
  self.fusion_style.blockSignals(False);self.fusion_style.setEnabled(bool(g));self.fusion_share.setEnabled(bool(g))
 def catalog_status(self,*args):
  import json
  g=self.catalog_genre.currentData();st=self.catalog_style.currentData()
  if not g:self.catalog_info.setText('Reconocimiento por prompt. Para fusionar, escribe «Fusión de Jazz y Flamenco».');return
  try:r=json.loads((H/'intensive_v430_full_style_engine/QA_EFFECTIVE_V430.json').read_text())['results'].get(g);supp=json.loads((H/'intensive_v430_full_style_engine/QA_SUPPLEMENT_V430.json').read_text()).get(g)
  except (OSError,ValueError):r=None;supp=None
  if not r:self.catalog_info.setText('Perfil pendiente de entrenamiento.');return
  info=r.get('styles',{}).get(st,{})
  n=(info.get('train',0) or sum(info.values())) if st else r['accepted']
  if not n and supp and supp['style']==st:n=supp['works']
  exploratory=(st and (st in r.get('exploratory_styles',[]) or not info.get('train',0))) or r['status']=='insufficient_data_for_validation' or n<15
  self.catalog_info.setText(f'{n} ejemplos · '+('perfil experimental con evidencia limitada' if exploratory else 'perfil de catálogo disponible para ensayo'))
  if g in ('Hip hop y rap','Reguetón'):
   from catalog_router import URBAN_NEW,URBAN_EXPLICIT
   route=g+'|'+(st or '*')
   if route in URBAN_NEW:self.catalog_info.setText(f'{URBAN_NEW[route]} obras de entrenamiento · perfil nuevo de investigación')
   elif st in URBAN_EXPLICIT.get(g,{}):self.catalog_info.setText(st+' · plantilla explícita disponible · repertorio insuficiente')
   ev=any(v['style']==route and v['status']=='verified' for v in getattr(self,'urban_routes',{}).values())
   self.catalog_info.setText(self.catalog_info.text()+' · '+('dinámica calibrada 4/4 (V465)' if route=='Hip hop y rap|Rap' and ev else 'fraseo calibrado 4/4' if ev else 'fraseo pendiente'))
  if g in ('Electrónica','New age y ambient'):
   from catalog_router import ELECTRONIC_NEW,ELECTRONIC_EXPLICIT
   route=g+'|'+(st or '*')
   if route in ELECTRONIC_NEW:self.catalog_info.setText(f'{ELECTRONIC_NEW[route]} obras de entrenamiento · perfil nuevo de investigación')
   elif st in ELECTRONIC_EXPLICIT.get(g,{}):self.catalog_info.setText(st+' · plantilla explícita disponible · repertorio insuficiente')
   ev=any(v['style']==route and v['status']=='verified' for v in getattr(self,'electronic_routes',{}).values())
   self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado 4/4' if ev else 'fraseo pendiente'))
  if g=='Reggae':
   from catalog_router import REGGAE_NEW
   route=g+'|'+(st or '*')
   if route in REGGAE_NEW:self.catalog_info.setText(f'{REGGAE_NEW[route]} obras de entrenamiento · perfil nuevo de investigación')
   ev=any(v['style']==route and v['status']=='verified' for v in getattr(self,'reggae_routes',{}).values())
   self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado 4/4' if ev else 'fraseo pendiente'))
  if g=='Tango':
   from tango_catalog import NEW
   if st in NEW:self.catalog_info.setText(st+' · patrón explícito · sin especialista independiente calibrado')
   else:
    ev=[v for v in getattr(self,'tango_routes',{}).values() if v['style']==g+'|'+(st or '*') and v['status']=='verified']
    self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in ev})) if ev else 'fraseo pendiente'))
  if g in ('Bolero','Bossa nova','Samba'):
   from brazil_catalog import NEW
   if st in NEW[g]:self.catalog_info.setText(st+' · plantilla explícita de instrumentación · sin especialista independiente calibrado')
   else:
    ev=[v for v in getattr(self,'brazil_routes',{}).values() if v['style']==g+'|'+(st or '*') and v['status']=='verified']
    self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in ev})) if ev else 'fraseo pendiente'))
  if g in ('Merengue','Bachata','cumbia'):
   from tropical_catalog import NEW
   if st in NEW[g]:self.catalog_info.setText(st+' · patrón explícito · sin especialista independiente calibrado')
   else:
    ev=any(v['style']==g+'|'+(st or '*') and v['status']=='verified' for v in getattr(self,'tropical_routes',{}).values())
    self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado 4/4' if ev else 'fraseo pendiente'))
  if g=='Salsa':
   from afrocuban_catalog import NEW
   if st in NEW:self.catalog_info.setText(st+' · patrón explícito 4/4 · sin especialista independiente calibrado')
   else:
    ev=any(v['style']==g+'|'+(st or '*') and v['status']=='verified' for v in getattr(self,'afrocuban_routes',{}).values())
    self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado 4/4' if ev else 'fraseo pendiente'))
  if g in ('Country','Folk'):
   from catalog_router import ROOTS_NEW
   route=g+'|'+(st or '*')
   if route in ROOTS_NEW:self.catalog_info.setText(f'{ROOTS_NEW[route]} obras de entrenamiento · perfil nuevo de investigación')
   ev=[v for v in getattr(self,'roots_routes',{}).values() if v['style']==route and v['status']=='verified']
   self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in ev})) if ev else 'fraseo pendiente'))
  if g in ('Funk','Soul'):
   from catalog_router import GROOVE_NEW
   route=g+'|'+(st or '*')
   if route in GROOVE_NEW:self.catalog_info.setText(f'{GROOVE_NEW[route]} obras de entrenamiento · perfil nuevo de investigación')
   ev=any(v['style']==route and v['status']=='verified' for v in getattr(self,'groove_routes',{}).values())
   joint=any(v['style']==route and v['status']=='verified' for v in getattr(self,'groove_joint_routes',{}).values())
   self.catalog_info.setText(self.catalog_info.text()+' · '+('fraseo calibrado' if ev else 'fraseo pendiente')+' · '+('groove calibrado 4/4' if joint else 'groove pendiente'))
  if g=='Blues':
   from catalog_router import BLUES_NEW,BLUES_INSTRUMENTAL
   if st in BLUES_NEW:self.catalog_info.setText(f'{BLUES_NEW[st]} obras de entrenamiento · perfil nuevo de investigación')
   if st in BLUES_INSTRUMENTAL:self.catalog_info.setText('Plantilla de instrumentación · no etiqueta independiente de repertorio')
   v0=[v for v in getattr(self,'blues_routes',{}).values() if v['style']==(st or '*') and v['status']=='verified']
   self.catalog_info.setText(self.catalog_info.text()+' · '+('especialista blues: '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in v0})) if v0 else 'especialista blues pendiente'))
  if g=='Flamenco':
   from flamenco_catalog import PALOS,NEW
   if st in NEW:self.catalog_info.setText(f'{st} · compás explícito {PALOS[st]["meter"][0]}/{PALOS[st]["meter"][1]} · reglas musicales, sin especialista aprendido')
   else:
    v0=[v for v in getattr(self,'flamenco_routes',{}).values() if v['style']==(st or '*') and v['status']=='verified']
    self.catalog_info.setText(self.catalog_info.text()+' · '+('especialista flamenco: '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in v0})) if v0 else 'especialista flamenco pendiente'))
  if g=='Jazz':
   from catalog_router import JAZZ_NEW
   if st in JAZZ_NEW:self.catalog_info.setText(f'{JAZZ_NEW[st]} obras de entrenamiento · perfil nuevo de investigación')
   v0=[v for v in getattr(self,'jazz_routes',{}).values() if v['style']==(st or '*') and v['status']=='verified']
   self.catalog_info.setText(self.catalog_info.text()+' · '+('especialista jazz: '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in v0})) if v0 else 'especialista jazz pendiente'))
  if g=='baladas':
   st0=st or 'general';v0=[v for v in getattr(self,'ballad_routes',{}).values() if v['style']==st0 and v['status']=='verified']
   self.catalog_info.setText(self.catalog_info.text()+' · '+('especialista de baladas: '+', '.join(sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in v0})) if v0 else 'especialista de baladas pendiente'))
  key=g+'|'+(st or '*');available=getattr(self,'identity_routes',{}).get(key,{}).get('status')=='verified'
  self.catalog_info.setText(self.catalog_info.text()+' · '+('identidad reforzada calibrada' if available else 'identidad anterior conservada'))
  if g=='Rock' and st and any(v['style']==st and v['status']=='verified' for v in getattr(self,'rock_routes',{}).values()):self.catalog_info.setText(self.catalog_info.text()+' · especialista disponible en plantillas calibradas')
  if g=='Rock' and st:
   ms=sorted({str(v['meter'][0])+'/'+str(v['meter'][1]) for v in getattr(self,'meter_rock_routes',{}).values() if v['style']==st and v['status']=='verified'})
   if ms:self.catalog_info.setText(self.catalog_info.text()+' · especialista ampliado: '+', '.join(ms)+' (investigación)')
 def journal(self,**changes):
  if self.session is None:return False
  try:self.session.update(**changes);return True
  except (OSError,ValueError,RuntimeError) as e:self.status.setText('No se pudo guardar la sesión: '+str(e));return False
 def selected_prompt(self,strict=False):
  from director_prompt_sync import effective
  return effective(self,strict)
 def draft(self):
  return dict(prompt=self.selected_prompt()[:2000],editor_prompt=self.prompt.toPlainText()[:2000],**(self.prompt_sync.state() if hasattr(self,'prompt_sync') else {}),seed=self.seed.value(),vary_seed=self.vary_seed.isChecked(),engine=self.engine_choice.currentData(),critique=self.critique_choice.currentData(),planning=self.planning_choice.currentData(),melodic=self.melodic_choice.currentData(),tension=self.tension_choice.currentData(),expression=self.expression_choice.currentData(),rubato=self.rubato_choice.currentData(),dynamics=self.dynamic_choice.currentData(),breathing=self.breath_choice.currentData(),identity=self.identity_choice.currentData(),rock=self.rock_choice.currentData(),ballad=self.ballad_choice.currentData(),jazz=self.jazz_choice.currentData(),flamenco=self.flamenco_choice.currentData(),blues=self.blues_choice.currentData(),groove=self.groove_choice.currentData(),roots=self.roots_choice.currentData(),afrocuban=self.afrocuban_choice.currentData(),tropical=self.tropical_choice.currentData(),brazil=self.brazil_choice.currentData(),tango=self.tango_choice.currentData(),reggae=self.reggae_choice.currentData(),electronic=self.electronic_choice.currentData(),urban=self.urban_choice.currentData(),**(self.specialist_controller.state() if hasattr(self,'specialist_controller') else {}))
 def save_draft(self):
  self.draft_timer.stop()
  return self.journal(draft=self.draft())
 def busy(self,flag):
  if hasattr(self,'cocomposer'):self.cocomposer.update_controls(flag)
  recording=hasattr(self,'cocomposer') and self.cocomposer.port is not None
  self.seed.setEnabled(not flag);self.vary_seed.setEnabled(not flag);self.trial_emotion.setEnabled(not flag);self.trial_emotion_button.setEnabled(not flag);self.history_table.setEnabled(not flag and not recording);self.evolution_mode.setEnabled(not flag);self.preset_panel.setEnabled(not flag and self.session is not None)
  self.free_structure.setEnabled(not flag and not recording);self.generate.setEnabled(not flag and not recording and self.session is not None);self.learn.setEnabled(not flag and not recording and self.session is not None);self.cancel.setEnabled(flag)
  if flag or recording:self.open_midi.setEnabled(False);self.open_audio.setEnabled(False)
  else:
   selected=bool(self.answer) if not hasattr(self,'transport') or self.transport.source=='generated' else len(self.cocomposer.history_paths())==1
   self.open_midi.setEnabled(selected);self.open_audio.setEnabled(selected)
  for k,btn in self.extra_audio.items():btn.setEnabled(not flag and bool(self.answer and self.answer.get(k)))
  for btn in self.rate_buttons:btn.setEnabled(not flag and bool(self.answer) and self.answer.get('active')=='V465 experimental')
  self.promote_button.setEnabled(not flag and self.learning_candidate is not None)
  self.rollback_button.setEnabled(not flag and self.learning_history);self.load_joint.setEnabled(not flag and self.joint_presets.count()>1);self.load_melodic.setEnabled(not flag and self.melodic_presets.count()>1);self.load_tension.setEnabled(not flag and self.tension_presets.count()>1);self.load_expression.setEnabled(not flag and self.expression_presets.count()>1);self.load_identity.setEnabled(not flag and self.identity_presets.count()>1);self.load_rock.setEnabled(not flag and self.rock_presets.count()>1);self.load_ballad.setEnabled(not flag and self.ballad_presets.count()>1);self.load_jazz.setEnabled(not flag and self.jazz_presets.count()>1);self.load_flamenco.setEnabled(not flag and self.flamenco_presets.count()>1);self.load_blues.setEnabled(not flag and self.blues_presets.count()>1);self.load_groove.setEnabled(not flag and self.groove_presets.count()>1);self.load_roots.setEnabled(not flag and self.roots_presets.count()>1);self.load_afrocuban.setEnabled(not flag and self.afrocuban_presets.count()>1);self.load_tropical.setEnabled(not flag and self.tropical_presets.count()>1);self.load_brazil.setEnabled(not flag and self.brazil_presets.count()>1);self.load_tango.setEnabled(not flag and self.tango_presets.count()>1);self.load_reggae.setEnabled(not flag and self.reggae_presets.count()>1);self.load_electronic.setEnabled(not flag and self.electronic_presets.count()>1);self.load_urban.setEnabled(not flag and self.urban_presets.count()>1)
  if hasattr(self,'specialist_controller'):self.specialist_controller.update_enabled(flag)
 def memory_state(self,state):
  c=state.get('counts',{});self.memory_summary.setText(f"Memoria: {c.get('technical',0)+c.get('legacy_technical',0)} evidencias técnicas · {c.get('listener',0)} valoraciones explícitas · {len(state.get('candidates',{}))} candidatos. Promoción automática desactivada.")
  cs=state.get('candidates',{});active=state.get('active',{});self.learning_history=active.get('type')=='preference'
  self.learning_candidate=next((v for v in reversed(list(cs.values())) if v['version']!=active.get('version') and v.get('kind')=='listener'),None)
 def rate_sample(self,verdict):
  if not self.answer:return
  text=self.rating_comment.toPlainText().strip()
  if len(text)>2000 or (verdict=='review' and not text):self.status.setText('Escribe una observación de hasta 2000 caracteres.');return
  try:
   for kind in ('midi','wav','result'):checked_artifact(self.answer,kind)
  except (OSError,ValueError,TypeError,KeyError):self.status.setText('Muestra alterada o ausente.');return
  self.request('rate',extra={'answer':self.answer,'verdict':verdict,'comment':text})
 def promote_candidate(self):
  d=self.learning_candidate
  if d and QMessageBox.question(self,'Aprobación explícita',f"Activar solo el modelo de recomendación de preferencias {d['version']}? No cambia el compositor. Huella: {d['weights_sha']}")==QMessageBox.StandardButton.Yes:self.request('promote',extra={'version':d['version'],'checksum':d['weights_sha']})
 def rollback_candidate(self):
  if QMessageBox.question(self,'Reversión','Recuperar el modelo de preferencias anterior?')==QMessageBox.StandardButton.Yes:self.request('rollback')
 def refresh_evolution_hint(self):
  mode=self.evolution_mode.currentData();entry=self.history_entries.get(self.selected_id())
  if mode=='new':msg='Nueva canción: incluso la misma semilla crea una realización diferente.'
  elif mode=='repeat':msg='Repetición exacta de una semilla; si seleccionas su MIDI, recupera la semilla efectiva.'
  elif entry:msg=f"Base: {entry['genre']} · {entry['bars']} compases · semilla {entry.get('seed')}."
  else:msg='Selecciona un solo MIDI del historial como base.'
  self.evolution_info.setText(msg)
 def set_evolution(self,mode):
  entry=self.history_entries.get(self.selected_id())
  if not entry or self.job:return
  self.evolution_mode.setCurrentIndex(self.evolution_mode.findData(mode));self.vary_seed.setChecked(False)
  if entry.get('seed') is not None:self.seed.setValue(entry['seed'])
  self.catalog_genre.setCurrentIndex(0);self.fusion_genre.setCurrentIndex(0)
  if mode=='continue':self.prompt.setPlainText('estructura: estribillo 8, puente 4, final 4;')
  else:
   prompt=entry['prompt']
   if mode=='variation':
    try:
     q=json.loads(checked_artifact(entry['answer'],'result').read_text())
     if q['request'].get('evolution',{}).get('mode')=='continue':
      from catalog_router import header
      g,st=q['request']['styles'][0];prompt=header(g,st)+f"{q['request']['bars']} compases;"
    except (OSError,ValueError,KeyError):pass
   self.prompt.setPlainText(prompt)
  self.status.setText('Base seleccionada. Indica los nuevos compases y pulsa Generar composición.' if mode=='continue' else 'Base seleccionada. Cambia la semilla o pulsa Generar composición.')
 def begin(self):self.request('generate')
 def audio_active(self):
  try:
   audition=getattr(self,'_result_preview',None)
   if audition is not None and not audition._closed:return True
   direct=getattr(self.tab,'_direct_transport',None);live=getattr(direct,'piano_live',None)
   if live is not None and getattr(live,'running',False):return True
   editor=self.tab.piano;engine=editor._studio_live() if hasattr(editor,'_studio_live') else None
   return bool(engine and getattr(engine,'running',False))
  except (RuntimeError,AttributeError):return True
 def idle_cycle(self):
  if self.auto_pending and not self.job and not self.stopping and not self.audio_active() and QApplication.activeWindow() is None:
   self.request('learn',automatic=True)
 def begin_learning(self):
  if hasattr(self,'cocomposer'):self.cocomposer.toggle_learning()
  else:self.request('learn')
 def request(self,action,automatic=False,extra=None):
  if self.session is None or self.closing or self.job or self.stopping or getattr(self.tab,'_isolated_director',None) is not None:return
  if action=='learn' and self.audio_active():self.status.setText('Detén la reproducción antes de revisar el aprendizaje.');return
  if getattr(getattr(self,'cocomposer',None),'port',None) is not None:return
  self.action=action;self.automatic=automatic
  if action=='generate':
   from keyboard_training_window import enabled
   extra=dict(extra or {});extra['personal_learning']=enabled()
  cocomp=bool(extra and extra.get('cocomposer'))
  evolution=None;reference=None
  if action=='generate' and not cocomp and self.engine_choice.currentData()!='catalog' and self.evolution_mode.currentData()!='new':self.status.setText('Selecciona el motor V467 para variar o continuar una composición.');return
  if action=='generate' and self.engine_choice.currentData()=='catalog' and not cocomp:
   evolution=self.evolution_mode.currentData()
   entry=self.history_entries.get(self.selected_id())
   if evolution in ('variation','continue') and not entry:self.status.setText('Selecciona un MIDI del historial como base.');return
   if evolution in ('variation','continue','repeat') and entry:reference=entry['answer']
  if action=='generate':
   self.stop_preview()
  if action=='learn':self.auto_pending=False
  prompt=self.prompt.toPlainText().strip()
  if action=='generate':
   try:
    if hasattr(self,'prompt_sync'):self.prompt_sync.flush()
    if cocomp and extra['cocomposer'].get('genre'):
     from catalog_router import header,exact
     from director_prompt_sync import leading_style,clean_header
     options=extra['cocomposer'];g,s=exact(options['genre'],options.get('style'))
     body=leading_style(clean_header(self.prompt.toPlainText())).strip()
     if options.get('use_fusion'):
      if self.catalog_genre.currentData()!=g or self.catalog_style.currentData()!=s or not self.fusion_genre.currentData():raise ValueError('Para usar Fusión, configura el mismo género y estilo principal en Género y motor, y el segundo género.')
      prompt=self.selected_prompt(strict=True).strip()
     else:prompt=header(g,s)+body
    else:prompt=self.selected_prompt(strict=True).strip()
    if self.engine_choice.currentData()=='catalog':
     from catalog_router import fold
     if 'autocritica:' not in fold(prompt) and self.critique_choice.currentData()=='corregir':prompt+='; autocrítica: corregir;'
     if 'planificacion:' not in fold(prompt) and self.planning_choice.currentData()=='global':prompt+='; planificación: global;'
     if 'melodia:' not in fold(prompt) and self.melodic_choice.currentData()=='development':prompt+='; melodía: desarrollo;'
     if 'tension:' not in fold(prompt) and self.tension_choice.currentData()=='expressive':prompt+='; tensión: expresiva;'
     if 'expresion:' not in fold(prompt) and self.expression_choice.currentData()=='coordinated':prompt+='; expresión: coordinada;'
     if 'rubato:' not in fold(prompt) and self.rubato_choice.currentData()=='soft':prompt+='; rubato: suave;'
     if 'dinamica:' not in fold(prompt) and self.dynamic_choice.currentData()=='phrase':prompt+='; dinámica: fraseo;'
     if 'respiracion:' not in fold(prompt) and self.breath_choice.currentData()=='phrase':prompt+='; respiración: fraseo;'
     if 'identidad:' not in fold(prompt) and self.identity_choice.currentData()=='reinforced':prompt+='; identidad: reforzada;'
     if hasattr(self,'specialist_controller') and not (cocomp and extra['cocomposer'].get('genre') and not extra['cocomposer'].get('use_fusion')):prompt=self.specialist_controller.effective(prompt)
   except ValueError as ex:self.status.setText(str(ex));return
  if action=='generate' and not prompt:self.status.setText('Escribe una instrucción musical.');return
  if action=='generate' and self.vary_seed.isChecked():
   used={self.seed.value()}|{e.get('seed') for e in self.history_entries.values()}
   seed=secrets.randbelow(2147483648)
   while seed in used:seed=secrets.randbelow(2147483648)
   self.seed.setValue(seed)
  if evolution=='new' and not self.vary_seed.isChecked():
   from catalog_router import fold
   def norm(x):return ' '.join(fold(x).strip(' ;').split())
   prior=next((e for e in self.history_entries.values() if norm(e['prompt'])==norm(prompt) and isinstance(e.get('seed'),int)),None)
   if prior and prior['seed']!=self.seed.value():
    reference=prior['answer']
  if action=='generate':
   self._previous_answer=self.answer
  job=uuid.uuid4().hex;pending=dict(id=job,action=action,prompt=prompt,seed=self.seed.value(),engine=self.engine_choice.currentData(),**(extra or {}))
  if evolution:pending.update(evolution=evolution,reference=reference)
  if not self.journal(draft=self.draft(),pending=pending,status='running'):return
  self.job=job;self.pending=pending;self.start_time=time.monotonic();self.busy(True);self.status.setText('Preparando motor aislado...');self.monitor.start()
  if self.process.state()==QProcess.Running:self.send()
  else:self.start_worker()
 def start_worker(self):
  if self.closing or self.process.state()!=QProcess.NotRunning:return
  if self.session is None:return
  if True:
   self.buffer='';self.err='';env=QProcessEnvironment.systemEnvironment()
   # Isolate research interpreter from the Qt application's dependency path.
   for key in ('PYTHONPATH','DYLD_FRAMEWORK_PATH','DYLD_LIBRARY_PATH','QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH'):env.remove(key)
   for key,val in {'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'1','PYTHONUNBUFFERED':'1'}.items():env.insert(key,val)
   env.insert('STEMMIDI_DIRECTOR_PARENT_PID',str(os.getpid()))
   self.process.setProcessEnvironment(env);self.process.setProgram(str(PYTHON));self.process.setArguments(['-u',str(P/'worker.py')]);self.process.start()
 def send(self):
  if self.pending:self.process.write((json.dumps(self.pending)+'\n').encode());self.pending=None
 def read_error(self):self.err=(self.err+bytes(self.process.readAllStandardError()).decode('utf-8','replace'))[-4000:]
 def read(self):
  self.buffer+=bytes(self.process.readAllStandardOutput()).decode('utf-8','replace')
  if len(self.buffer)>1048576:self.fail('Respuesta demasiado grande');self.stop();return
  while '\n' in self.buffer:
   line,self.buffer=self.buffer.split('\n',1)
   if not line.startswith(PREFIX):continue
   try:z=json.loads(line[len(PREFIX):])
   except ValueError:continue
   stage=z.get('stage')
   if stage=='ready':self.send();continue
   if z.get('id') not in (None,self.job):continue
   if not self.job:continue
   if stage=='done':
    try:
     for kind in ('midi','wav','result')+tuple(k for k in ('bass_wav','voice_wav','voice_mix','voice_midi') if k in z):checked_artifact(z,kind)
    except (OSError,ValueError,TypeError,KeyError):self.fail('Resultado no válido');continue
    try:
     request=json.loads(pathlib.Path(z['result']).read_text())['request']
     omitted=[w for w in request.get('prompt_warnings',[]) if 'especialista' in str(w.get('option','')) or w.get('option')=='rock ampliado']
    except (OSError,ValueError,KeyError,TypeError):self.fail('No se pudo comprobar la ruta musical aplicada');continue
    if omitted:
     reasons='; '.join(str(w.get('option',''))+': '+str(w.get('reason','')) for w in omitted)
     self.fail('Especialistas solicitados no compatibles con la ruta elegida. '+reasons+'. Selecciona un solo género compatible o cambia explícitamente esos especialistas a motor automático.');continue
    if self.history_store is not None:
     try:self.history_store.add(z);self.refresh_history(z['artifact_id'])
     except (OSError,ValueError,sqlite3.Error,TypeError,KeyError) as e:self.fail('Resultado guardado, pero no se pudo actualizar el historial: '+str(e));continue
    if not self.journal(last=z,pending=None,status='completed',result_valid=True):
     self.fail('Resultado generado, pero no se pudo registrar la sesión.');continue
    self.answer=z
    if hasattr(self.dialog,'transport_header'):self.dialog.transport_header.update_badge()
    self.planning_summary.clear();self.melodic_summary.clear();self.tension_summary.clear();self.expression_summary.clear();self.identity_summary.clear();self.rock_summary.clear();self.ballad_summary.clear();self.jazz_summary.clear();self.flamenco_summary.clear();self.blues_summary.clear();self.groove_summary.clear();self.roots_summary.clear();self.afrocuban_summary.clear();self.tropical_summary.clear();self.brazil_summary.clear();self.tango_summary.clear();self.reggae_summary.clear();self.electronic_summary.clear();self.urban_summary.clear()
    generation_notice=''
    result_request={}
    try:
     result_request=json.loads(pathlib.Path(z['result']).read_text())['request']
     plan=result_request.get('global_metrics')
     if plan:self.planning_summary.setText(f"Plan previo: {plan['planned_bars']} compases · {100*plan['activity_jaccard']:.1f} % coincidencia de actividad · {len(plan['reprise_chord_changes'])} cambios armónicos por reexposición.")
     joint=result_request.get('joint_metrics')
     if joint:self.planning_summary.setText(self.planning_summary.text()+f" · {len(joint['stage_order'])} etapas conjuntas auditadas.")
     mm=result_request.get('melodic_metrics')
     if mm:self.melodic_summary.setText(f"Desarrollo melódico: {len(mm['forecasts'])} frases previstas · {len(mm['edits'])} notas modificadas · motivo inicial protegido.")
     req0=result_request;tm=req0.get('tension_metrics',{});cm=req0.get('cadence_metrics',[])
     generation_notice=' · '.join(filter(None,(req0.get('inferred_style'),req0.get('drum_trial_skipped'))))
     co=req0.get('cocomposer')
     if co:generation_notice=f"CoCompositor · {co['source_bars']} compases base · {co['added_notes']} notas añadidas · original {'protegido' if co['protected'] else 'no incluido'}"
     trace=req0.get('engine_trace')
     if trace:
      routes=trace.get('candidate_models',[]);neural=sum(bool(r.get('neural_harmony_used')) for r in routes);drums=sum(bool(r.get('neural_drums')) for r in routes)
      generation_notice+=f' · Candidatos: {len(routes)}; armonía neuronal {neural}/{len(routes)}; batería neuronal {drums}/{len(routes)} · arreglo sobre armonía de base'
     evo=req0.get('evolution',{})
     if evo.get('mode')=='continue':generation_notice+=(' · ' if generation_notice else '')+f"{evo['preserved_bars']} compases intactos + {evo['added_bars']} nuevos"
     elif evo.get('mode')=='variation':generation_notice+=(' · ' if generation_notice else '')+f"{evo['changed_bars']} compases variados de {req0['bars']}"
     elif evo.get('mode')=='new':generation_notice+=(' · ' if generation_notice else '')+'Nueva realización'
     kh=req0.get('keyboard_harmony',[])
     if kh:generation_notice+=' · armonía personal: '+str(len(kh))+' acordes adaptados'
     kl=req0.get('keyboard_learning',[])
     if kl:generation_notice+=' · aprendizaje personal: '+str(sum(x['notes_adjusted'] for x in kl))+' notas ajustadas'
     em=req0.get('v466_trial_metrics',{}).get('emotion')
     if em:
      labels={'happy':'Alegre','sad':'Triste','romantic':'Romántico','quiet':'Tranquilo','angry':'Enfadado','magnificent':'Majestuoso','warm':'Cálido','funny':'Divertido','exciting':'Excitante','fear':'Miedo','lazy':'Relajado'}
      generation_notice+=' · Emoción: '+labels.get(em['label'],em['label'])+f" ({em['edits']} notas expresivas)"

     dm=req0.get('punk_neural_drum_metrics')
     if dm:self.rock_summary.setText(f"Batería neuronal Punk: {len(dm['generated_bars'])} compases generados · {dm['new_attacks']} ataques nuevos · {dm['removed_attacks']} sustituidos. Candidato de escucha.")
     if tm:self.tension_summary.setText(f"Tensión: {len(tm['realized_changes'])} transiciones revisadas · cadencia final preservada.")
     if cm:self.tension_summary.setText(self.tension_summary.text()+f" {len(cm)} cadencias solicitadas realizadas · {sum(x['melodic_resolution'] for x in cm)} resoluciones melódicas.")
     ex=req0.get('expressive_metrics',{})
     if ex:self.expression_summary.setText(f"Expresión: {len(ex['edits'])} notas ajustadas · {len(ex['forecasts'])} previsiones · {len(ex['breath_edits'])} pausas respiratorias · {len(ex['phrase_dynamic_bars'])} compases de fraseo dinámico · {len(ex['tempo_map'])} cambios de tempo compartido.")
     im=req0.get('identity_metrics',{})
     if im:self.identity_summary.setText(f"Identidad: {im['route']} · {im['evaluated_candidates']} candidatos · realización {im['selected_index']+1} elegida · margen interno {im['baseline']['classification']['detector_margin']:.2f} → {im['selected']['classification']['detector_margin']:.2f}.")
     rm=req0.get('rock_metrics',{})
     if rm:self.rock_summary.setText(f"Especialista rock: {len(rm['bars'])} compases revisados · {len(rm['edits'])} notas ajustadas · {rm['rolled_back_bars']} compases protegidos por reversión.")
     mm0=req0.get('rock_meter_metrics',{})
     if mm0:self.rock_summary.setText(f"Rock ampliado: {mm0['meter'][0]}/{mm0['meter'][1]} · {len(mm0['bars'])} compases revisados · {len(mm0['edits'])} notas ajustadas · investigación privada.")
     bm=req0.get('ballad_metrics',{})
     if bm:self.ballad_summary.setText(('Plantilla automática · ' if req0.get('ballad_auto_template') else '')+f"Baladas: {bm['style']} · {len(bm['edits'])} notas ajustadas · {bm['forecasts']} previsiones aceptadas · investigación privada.")
     jm=req0.get('jazz_metrics',{});ji=req0.get('jazz_resource_metrics',{})
     if jm:self.jazz_summary.setText(('Plantilla automática · ' if req0.get('jazz_auto_template') else '')+f"Jazz: {jm['style']} · {len(jm['edits'])} notas ajustadas · investigación privada.")
     if ji:self.jazz_summary.setText(f"Recursos jazz: {sum(len(z) for z in ji['walking'].values())} compases walking · {sum(len(z) for z in ji['swing'].values())} ataques swing · {len(ji['extended_bars_realized'])} compases con séptima · {sum(len(z) for z in ji['improvisation'].values())} notas de solo variadas.")
     fm=req0.get('flamenco_metrics',{});fp=req0.get('flamenco_palo_metrics',{})
     if fm:self.flamenco_summary.setText(f"Flamenco aprendido: {fm['style']} · {len(fm['edits'])} notas ajustadas · investigación privada.")
     if fp:self.flamenco_summary.setText(f"{fp['palo']} · compás por reglas · {fp['rasgueo_groups']} rasgueos · {fp['picado_notes']} notas de picado · {fp['palmas_hits']} palmas GM.")
     bm0=req0.get('blues_metrics',{});br0=req0.get('blues_resource_metrics',{})
     if bm0:self.blues_summary.setText(f"Blues aprendido: {bm0['style']} · {len(bm0['edits'])} notas ajustadas · investigación privada.")
     if br0:self.blues_summary.setText(f"Blues por reglas · {br0['cycles']} ciclos de doce compases · {len(br0['bend_curves'])} curvas de bending · {br0['bass_notes']} notas de bajo.")
     gm0=req0.get('groove_metrics',{});gj0=req0.get('groove_joint_metrics',{});gi0=req0.get('groove_resource_metrics',{})
     if gm0:self.groove_summary.setText(f"Fraseo funk/soul: {gm0['style']} · {len(gm0['edits'])} notas ajustadas.")
     if gj0:self.groove_summary.setText(f"Groove aprendido: {gj0['style']} · {len(gj0['edits'])} ataques ajustados.")
     if gi0:self.groove_summary.setText(f"Groove por reglas · {gi0['aligned_bass_kick']} ataques de bajo alineados · {gi0['slap_octaves']} octavas slap · {gi0['horn_section_attacks']} ataques de sección.")
     rm0=req0.get('roots_metrics',{});ri0=req0.get('roots_resource_metrics',{})
     if rm0:self.roots_summary.setText(f"Fraseo country/folk: {rm0['style']} · {len(rm0['edits'])} notas ajustadas.")
     if ri0:self.roots_summary.setText(f"Recursos acústicos por reglas · {ri0['finger_attacks']} ataques fingerpicking · {ri0['chicken_attacks']} chicken picking · {ri0['banjo_notes']} notas de banjo · {ri0['fiddle_notes']} de violín. Mandolina: aproximación GM si se solicita.")
     am0=req0.get('afrocuban_metrics',{});ar0=req0.get('afrocuban_resource_metrics',{})
     if am0:self.afrocuban_summary.setText(f"Fraseo salsa aprendido: {len(am0['edits'])} notas ajustadas.")
     if ar0:self.afrocuban_summary.setText(f"{ar0['style']} por reglas · clave {ar0['direction']} · {ar0['cycles']} ciclos · {ar0['anticipations']} anticipaciones · {ar0['montuno_groups']} grupos de montuno.")
     tm0=req0.get('tropical_metrics',{});tr0=req0.get('tropical_resource_metrics',{})
     if tm0:self.tropical_summary.setText(f"Fraseo tropical aprendido: {tm0['style']} · {len(tm0['edits'])} notas ajustadas.")
     if tr0:self.tropical_summary.setText(f"{tr0['style']} por reglas · {tr0['lead_notes']} notas de melodía · {tr0['rhythm_groups']} grupos de acompañamiento · percusión aproximada GM.")
     brm=req0.get('brazil_metrics',{});brr=req0.get('brazil_resource_metrics',{})
     if brm:self.brazil_summary.setText(f"Fraseo bolero/brasil aprendido: {brm['style']} · {len(brm['edits'])} notas ajustadas.")
     if brr:self.brazil_summary.setText(f"{brr['style']} por reglas · {brr['syncopated_chords']} ataques sincopados · {brr['extended_bars']} compases con acordes de color · percusión aproximada GM.")
     tgm=req0.get('tango_metrics',{});tgr=req0.get('tango_resource_metrics',{})
     if tgm:self.tango_summary.setText(f"Fraseo tango aprendido: {tgm['style']} · {len(tgm['edits'])} notas ajustadas.")
     if tgr:self.tango_summary.setText(f"{tgr['style']} por reglas · {len(tgr['arrastres'])} aproximaciones de arrastre · {tgr['expressive_attacks']} ataques expresivos · bandoneón aproximado GM.")
     rgm=req0.get('reggae_metrics',{});rgr=req0.get('reggae_resource_metrics',{})
     if rgm:self.reggae_summary.setText(f"Fraseo jamaicano aprendido: {rgm['style']} · {len(rgm['edits'])} notas ajustadas.")
     if rgr:self.reggae_summary.setText(f"{rgr['pattern']} por reglas · {rgr['skank_groups']} ataques de guitarra · {rgr['bubble_groups']} grupos de órgano · {rgr['echo_groups']} repeticiones MIDI, no efecto de audio.")
     elm=req0.get('electronic_metrics',{});elr=req0.get('electronic_resource_metrics',{})
     if elm:self.electronic_summary.setText(f"Fraseo electrónico aprendido: {elm['style']} · {len(elm['edits'])} notas ajustadas.")
     if elr:self.electronic_summary.setText(f"{elr['family']} por reglas · {len(elr['sections'])} secciones · {elr['arp_notes']} notas de arpegio · {elr['cc11']+elr['cc74']} eventos CC · sin DSP propio.")
     urm=req0.get('urban_metrics',{});urr=req0.get('urban_resource_metrics',{})
     if urm:self.urban_summary.setText(f"{'Dinámica urbana aprendida' if urm['config'].get('anchor_velocity') else 'Fraseo urbano aprendido'}: {urm['style']} · {len(urm['edits'])} notas ajustadas.")
     if urr:self.urban_summary.setText(f"{urr['family']} por reglas · {len(urr['sections'])} secciones · {urr['roll32']+urr['roll_triplet']} notas de redobles · {len(urr['slides'])} deslizamientos MIDI · bajo GM en MIDI.")
     if 'bajo 808' in req0.get('urban_resources',[]):self.urban_summary.setText(self.urban_summary.text()+' · 808 sintetizado en WAV.')
     if req0.get('voice_guide_metrics'):
      kind=req0['voice_guide_metrics']['kind']
      text={'offline_spoken_guide':'Guía hablada española, no canto.','formant_singing':'Canto afinado por formantes, melodía MIDI editable; no voz neuronal.','rhythmic_speech':'Rap por voz hablada sincronizada al pulso; no interpretación neuronal.'}.get(kind,kind)
      self.urban_summary.setText(self.urban_summary.text()+' · '+text)
    except (OSError,ValueError,TypeError,KeyError):pass
    self.rating_comment.clear()
    advice=z.get('recommendation')
    if advice:
     if advice.get('needs_revalidation'):self.memory_summary.setText('Preferencias: nuevas valoraciones pendientes de revalidación.')
     elif advice.get('advisory_only'):self.memory_summary.setText(f"Estimación experimental de aceptación: {100*advice['estimated_acceptance']:.0f} %. No es un juicio musical ni modifica la composición.")
    try:
     m=result_request['critique_metrics'];flags=sum(len(x.get('flags',[])) for x in m['windows'])
     e=result_request['ensemble_metrics'];self.critique_summary.setText(f"Autocrítica: {len(m['edits'])+len(e['edits'])} cambios · {flags} avisos de frase · {sum(e['after']['flag_counts'].values())} avisos de conjunto · {len(m['after']['silent_bars'])} compases en silencio. Evaluación técnica, no aprobación auditiva.")
    except (OSError,ValueError,TypeError,KeyError):self.critique_summary.setText('')
    self.auto_pending=False;self.done_time=time.monotonic();self.job=None;self.monitor.stop();self.busy(False);self.refresh_evolution_hint();self.status.setText(f"{z['notes']} notas · {z['active']} · {z['decision']} · {z['total_ms']/1000:.2f} s. {'Resultado reutilizado.' if z.get('cache_hit') else 'MIDI listo para abrir.'}"+(' · '+generation_notice if generation_notice else ''))
    if hasattr(self,'cocomposer') and self.cocomposer.co_pending:
     info=result_request.get('cocomposer')
     if info:self.cocomposer.generation_done(z,info)
   elif stage=='rated':
    self.memory_state(z['memory']);self.auto_pending=True;self.journal(pending=None,status='completed');self.job=None;self.monitor.stop();self.busy(False);self.status.setText('Valoración registrada.' if z['added'] else 'Valoración ya registrada.');self.rating_comment.clear()
   elif stage=='keyboard_learned':
    self.journal(pending=None,status='completed');self.job=None;self.monitor.stop();self.busy(False)
    report=z['training'];notice=report['status']
    if 'notes' in report:notice+=f" · {report['samples']} tomas · {report['notes']} notas"
    self.status.setText(notice)
    if hasattr(self,'cocomposer'):self.cocomposer.detail.setText(notice);self.cocomposer.display_info.setText(notice)
   elif stage=='learned':
    self.memory_state(z['memory']);self.journal(pending=None,status='completed');self.job=None;self.monitor.stop();self.busy(False);self.status.setText('Aprendizaje: '+str(z['training']['status']))
   elif stage=='error':self.fail(z.get('message','Error de cálculo'))
   else:self.status.setText({'loading':'Cargando modelos verificados...','compose':'Generando y auditando...','learning':'Revisando memoria y regresiones...'}.get(stage,'Motor en ejecución...'))
 def fail(self,message):
  if self.action=='generate':
   self.answer=getattr(self,'_previous_answer',None) or self.answer
   self.stop_preview()
   self.journal(pending=None,status='cancelled' if str(message).startswith('Cancelado') else 'failed',result_valid=bool(self.answer))
   message=str(message)+' · No hay resultado nuevo. El MIDI anterior sigue guardado.'
  else:self.journal(pending=None,status='cancelled' if str(message).startswith('Cancelado') else 'failed')
  self.job=None;self.pending=None;self.monitor.stop();self.busy(False);self.status.setText(str(message));self.status.setToolTip(str(message))
  if hasattr(self,'cocomposer') and self.cocomposer.co_pending:self.cocomposer.generation_failed(message)
 def check(self):
  if not self.job:return
  if self.action=='learn' and self.automatic and (QApplication.activeWindow() is not None or self.audio_active()):self.auto_pending=True;self.stop();return
  if time.monotonic()-self.start_time>1800:self.stop();return
  try:
   import psutil
   pid=int(self.process.processId())
   if pid and psutil.Process(pid).memory_info().rss>5*1024**3:self.stop()
  except Exception:pass
 def stop(self):
  self.pending=None;self.stopping=True;self.job=None;self.monitor.stop();self.status.setText('Cancelando proceso...');self.busy(True)
  pid=int(self.process.processId())
  # Worker creates its own process group; never signal unrelated processes.
  try:
   if pid and os.getpgid(pid)==pid:os.killpg(pid,signal.SIGTERM)
   else:self.process.kill()
  except ProcessLookupError:pass
  if self.process.state()==QProcess.NotRunning:self.stopping=False;self.fail('Cancelado. El proyecto no se ha modificado.')
  else:QTimer.singleShot(1500,lambda:self.escalate_stop(pid))
 def escalate_stop(self,pid):
  if not self.stopping or not pid or int(self.process.processId())!=pid:return
  self.forced_stops+=1
  try:
   if os.getpgid(pid)==pid:os.killpg(pid,signal.SIGKILL)
   else:self.process.kill()
  except ProcessLookupError:pass
 def finished(self,*args):
  self.read_error();self.read()
  if self.stopping:self.stopping=False;self.fail('Cancelado. El proyecto no se ha modificado.')
  elif self.job:self.fail('El proceso terminó sin resultado: '+self.err[-500:])
 def error(self,e):
  if self.job and not self.stopping:self.fail(self.process.errorString())
 def import_result(self):
  try:f=self.transport.selected_midi() if hasattr(self,'transport') else checked_artifact(self.answer,'midi') if self.answer else None
  except (OSError,ValueError,TypeError,KeyError):self.status.setText('MIDI ausente o alterado; importación rechazada.');return False
  if not f:return False
  self.stop_preview()
  ok=self.tab.piano.insert_generated_midi(f)
  if ok:self.status.setText('MIDI abierto en Piano Roll · Deshacer/Rehacer disponible. El original permanece intacto.')
  return ok
 def append_result(self):
  try:f=self.transport.selected_midi()
  except (OSError,ValueError,TypeError,KeyError):self.status.setText('MIDI ausente o alterado.');return False
  if not f:return False
  self.stop_preview()
  try:ok=self.tab.piano.append_generated_midi(f)
  except (ValueError,OSError,TypeError,EOFError) as ex:self.status.setText(str(ex));return False
  self.status.setText('MIDI añadido desde el cursor · Deshacer/Rehacer disponible.' if ok else 'Abre primero un Piano Roll con un MIDI.')
  return ok
 def play(self):
  return self.transport.play_selection() if hasattr(self,'transport') else self.play_kind('wav')
 def stop_preview(self):
  if hasattr(self,'transport'):self.transport.reset()
  player=getattr(self,'_result_preview',None)
  if player is not None:
   self._result_preview=None
   player.stop_preview()
   player.close()
   player.deleteLater()
 def play_kind(self,kind):
  if kind=='wav' and hasattr(self,'transport'):return self.transport.play_selection()
  if not self.answer:return False
  from director_preview import DirectorPreview
  try:f=checked_artifact(self.answer,kind)
  except (OSError,ValueError,TypeError,KeyError):self.status.setText('Archivo ausente o alterado; reproducción rechazada.');return False
  self.stop_preview()
  player=DirectorPreview(self.dialog);self._result_preview=player
  def closed(*args):
   if getattr(self,'_result_preview',None) is player:self._result_preview=None
   player.deleteLater()
  player.finished.connect(closed)
  player.show()
  if not player.load(f,autoplay=True):
   self.stop_preview();return False
  player.raise_();player.activateWindow()
  return True
 def shutdown(self):
  if hasattr(self,'cocomposer'):self.cocomposer.close_input()
  if hasattr(self,'transport'):self.transport.shutdown()
  self.stop_preview()
  if self.closing:return self.process.state()==QProcess.NotRunning
  self.closing=True;self.idle.stop();self.save_draft()
  if self.process.state()!=QProcess.NotRunning:
   if self.job or self.stopping:self.stop()
   else:self.process.closeWriteChannel()
   self.process.waitForFinished(1500)
  if self.process.state()!=QProcess.NotRunning:
   if not self.stopping:self.stop()
   self.escalate_stop(int(self.process.processId()));self.process.waitForFinished(1000)
  if self.process.state()!=QProcess.NotRunning:
   self.closing=False;return False
  if self.session:self.session.close()
  return True
def install():
 from piano_roll_transaction_repair import install as install_roll_transactions
 install_roll_transactions()
 from studio_ai_director_dialog import AIDirectorDialog
 if getattr(AIDirectorDialog,'_consolidated_installed',False):return
 original=AIDirectorDialog.__init__;close=AIDirectorDialog.closeEvent;old_generate=AIDirectorDialog._generate
 def init(self,*a,**kw):
  from neural_music_registry import get_approved
  try:
   approved=get_approved()
   tab=a[0] if a else kw.get('tab')
   if approved and tab is not None:
    tab._neural_model_reviewed=True;tab._neural_model_path=str(approved)
  except (OSError,ValueError,KeyError):pass
  original(self,*a,**kw)
  idx=self.song_engine.findData('neural')
  if idx>=0:self.song_engine.setItemText(idx,'Neuronal multipista · modelo anterior')
  if getattr(self,'_candidate_reviewed',False):
   self.review_state.setText('Modelo anterior autorizado · V467 experimental en Director avanzado')
  from director_layout_repair import reflow_advanced,compact_dialog
  self.consolidated=ConsolidatedPage(self);reflow_advanced(self.consolidated);self.consolidated.prompt_sync=PromptSync(self.consolidated);self.pages.addTab(self.consolidated,'Director avanzado');compact_dialog(self)
  from director_transport import install_header
  install_header(self)
  # Cache the real dialog; preserve every widget, session and warm worker.
  self.setAttribute(Qt.WA_DeleteOnClose,False)
  self._director_hidden=False
  QApplication.instance().aboutToQuit.connect(self.consolidated.shutdown)
  QTimer.singleShot(250,self.consolidated.start_worker)
 def closing(self,event):
  from PySide6.QtCore import QSettings
  if not hasattr(self,'consolidated'):return close(self,event)
  if self._director_hidden:event.accept();return
  if self.consolidated.cocomposer.port:self.consolidated.cocomposer.end_record()
  self._unlink_native_owner()
  self.hide()
  self.consolidated.stop_preview()
  self.consolidated.transport.release_click_audio()
  self.consolidated.save_draft()
  job=getattr(self,'_generation_job',None)
  if job is not None and not getattr(job,'_done',False):job.cancel()
  QSettings('StemMIDI Studio','Composition Director').setValue('floating_window_geometry',self.saveGeometry())
  self.hide()
  self._director_hidden=True
  for name in ('_layout_summary_timer','_layout_adaptive_timer'):
   timer=getattr(self.consolidated,name,None)
   if timer is not None:timer.stop()
  # Redock only the shared battery panel; keep the remaining dialog alive.
  panel=self.tab.drum_ai_panel
  compact=getattr(self,'_compact_drum',None)
  if compact is not None:compact.restore();self._compact_drum=None
  panel.hide()
  self._generator_battery_body.removeWidget(panel)
  panel.setParent(self.tab.drum_ai_footer)
  layout=self.tab.drum_ai_footer.layout()
  if layout.indexOf(panel)<0:layout.insertWidget(0,panel)
  panel.show()
  other=getattr(self.tab._composer_window,'compact',None)
  if other is not None:other.apply_drum()
  event.accept()
 def resume(self):
  if not getattr(self,'_director_hidden',False):return
  other=getattr(self.tab._composer_window,'compact',None)
  if other is not None:other.restore_drum()
  from director_generators_layout import DrumCompact
  panel=self.tab.drum_ai_panel
  panel.hide()
  self.tab.drum_ai_footer.layout().removeWidget(panel)
  self._generator_battery_body.insertWidget(0,panel,3)
  self._compact_drum=DrumCompact(self)
  panel.show()
  self._director_hidden=False
  self.consolidated._last_adaptive_width=None
  for name in ('_layout_summary_timer','_layout_adaptive_timer'):
   timer=getattr(self.consolidated,name,None)
   if timer is not None:timer.start()
  self.consolidated.start_worker()
 AIDirectorDialog.resume_cached=resume
 def generate(self,*a,**kw):
  if getattr(getattr(self,'consolidated',None),'job',None):
   self.song_status.setText('El director avanzado está ocupado.');return
  return old_generate(self,*a,**kw)
 AIDirectorDialog._generate=generate
 AIDirectorDialog.__init__=init;AIDirectorDialog.closeEvent=closing;AIDirectorDialog._consolidated_installed=True


 # Respect the original save/discard/cancel dialog; shutdown only after consent.
 import project_exit_guard
 confirm=project_exit_guard.confirm_exit
 def confirm_with_director(main):
  if not confirm(main):return False
  return True
 project_exit_guard.confirm_exit=confirm_with_director
 def shutdown_director(main):
  pages=[w for w in QApplication.allWidgets() if isinstance(w,ConsolidatedPage)]
  return all(w.shutdown() for w in pages)
 project_exit_guard.shutdown_director=shutdown_director
