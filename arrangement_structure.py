"""Validated, shared arrangement structure: bar counts are exact."""
ROWS=(('intro','Introducción',0,4),('verse','Estrofa',2,8),('chorus','Estribillo',2,8),('bridge','Puente',1,4),('solo','Solo',1,4),('outro','Final',0,4))
DEFAULT={'intro':4,'outro':4,'verses':2,'choruses':2,'bridges':1,'solos':1,'verse_bars':8,'chorus_bars':8,'bridge_bars':4,'solo_bars':4,'total':48}
NAMES={'intro':'intro','verse':'estrofa','chorus':'estribillo','bridge':'puente','solo':'solo','outro':'final'}
def sections(a):
    result=[];pos=0
    def add(kind,num,size):
        nonlocal pos
        if not 1<=size<=128:raise ValueError('Compases por sección: 1–128.')
        result.append((kind,num,pos,pos+size));pos+=size
    for k in ('intro','outro'):
        if not 0<=int(a[k])<=32:raise ValueError('Introducción y final: 0–32 compases.')
    if a['intro']:add('intro',1,int(a['intro']))
    counts={k:int(a[k+'s'] if k!='chorus' else a['choruses']) for k in ('verse','chorus','bridge','solo')}
    if any(not 0<=v<=8 for v in counts.values()):raise ValueError('Número de secciones: 0–8.')
    # Alternate verses and choruses, place bridge/solo before a late chorus.
    sequence=[]
    for i in range(max(counts['verse'],counts['chorus'])):
        if i<counts['verse']:sequence.append(('verse',i+1))
        if i<counts['chorus']:sequence.append(('chorus',i+1))
    index=max(0,len(sequence)-1) if sequence and sequence[-1][0]=='chorus' else len(sequence)
    extra=[(k,i+1) for i in range(max(counts['bridge'],counts['solo'])) for k in ('bridge','solo') if i<counts[k]]
    sequence[index:index]=extra
    for k,i in sequence:add(k,i,int(a[k+'_bars']))
    if a['outro']:add('outro',1,int(a['outro']))
    if not 4<=pos<=256:raise ValueError('La canción debe tener entre 4 y 256 compases.')
    return result,pos
def validate(a):
    form,total=sections(a)
    if int(a['total'])!=total:raise ValueError(f'Estructura: las secciones suman {total} compases, pero el total solicitado es {a["total"]}. Ajusta los compases o usa el total calculado.')
    return form
def directive(a):
    return 'estructura: '+', '.join(f'{NAMES[k]} {hi-lo}' for k,i,lo,hi in validate(a))+';'
