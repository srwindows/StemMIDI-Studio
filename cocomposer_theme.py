"""Develop the user's actual musical material in a fresh arrangement."""
import collections,math
import mido

def phase(j,n,period):
    """A, A', A, bridge, reprise, development, climax, coda."""
    if j<n:return 'tema'
    k=(j-n)//period
    return ('variación','reexposición','puente','reexposición','desarrollo','clímax','coda')[k%7]

def source_bar(j,n):
    return j if j<n else max(0,n-8)+(j-n)%min(n,8)

def build_theme(a,bounds,protect,program,allowed,channel,seed):
    """Derive all attacks from a real source voice, not a new random melody.

    Re-expositions preserve source pitch/relative onsets; development alters
    register, articulation and accent, with phrase-end resolution. Source
    data remains immutable. All events are bounded and collisions resolved.
    """
    n=a['bars'];period=min(n,8);target=len(bounds);end=bounds[-1][1]
    origin=[x for x in a['events'] if x[4]==program]
    bybar=collections.defaultdict(list)
    for st,en,p,v,pr,ch in origin:
        j=next((i for i,(lo,hi,*_) in enumerate(a['boundaries']) if lo<=st<hi),None)
        if j is not None:bybar[j].append((st,en,p,v))
    rows=[];metrics=[];allowed=set(allowed);midvel=max(1,sorted(x[3] for x in origin)[len(origin)//2])
    for j in range(n if protect else 0,target):
        k=source_bar(j,n);lo,hi,*_=bounds[j];slo,shi,*_=a['boundaries'][k]
        kind=phase(j,n,period);ratio=(hi-lo)/(shi-slo);found=bybar[k];produced=0
        # Reprise preserves the original contour and rhythm; contrast changes
        # register on upper notes only. Retain bass and harmonic skeleton.
        low=min((z[2] for z in found),default=60);high=max((z[2] for z in found),default=60)
        for st,en,p,v in found:
            t=lo+round((st-slo)*ratio);duration=max(1,round((en-st)*ratio));pitch=p
            if kind in ('variación','desarrollo','clímax','puente') and p>=max(low+7,high-5):
                direction=1 if (seed+j//period)%2==0 else -1
                if kind=='clímax':direction=1
                if kind=='puente':direction=-1
                shifted=p+12*direction
                if shifted in allowed:pitch=shifted
                if kind in ('variación','desarrollo') and (k%2==1):
                    # Slightly alter phrase articulation, preserving rhythmic
                    # cell/onset and the pitch-class identity.
                    duration=max(1,round(duration*(.82 if kind=='variación' else 1.10)))
            if pitch not in allowed:
                candidates=[q for q in allowed if q%12==p%12]
                if not candidates:continue
                pitch=min(candidates,key=lambda q:abs(q-p))
            # Real source phrasing plus a moderate section gain; avoid
            # reproducing the very low input velocity as inaudible repeats.
            lift={'tema':0,'variación':7,'reexposición':4,'puente':-4,'desarrollo':8,'clímax':13,'coda':-3}[kind]
            vel=v if kind=='tema' else min(112,max(12,round(v+max(0,52-midvel)+lift)))
            if kind=='coda' and j==target-1:duration=max(duration,hi-t)
            rows.append([t,min(end,t+duration),pitch,vel]);produced+=1
        if produced:metrics.append({'bar':j+1,'source_bar':k+1,'section':kind,'notes':produced})
    # Same pitch on one channel cannot overlap; preserve every attack by
    # shortening preceding release rather than deleting motif attacks.
    rows.sort(key=lambda z:(z[0],z[2]));last={}
    for row in rows:
        t,en,p,v=row
        if p in last and last[p][1]>t:last[p][1]=t
        last[p]=row
    events=[]
    for t,en,p,v in rows:
        if en>t:events.extend([(t,1,mido.Message('note_on',channel=channel,note=p,velocity=v)),(en,0,mido.Message('note_off',channel=channel,note=p,velocity=0))])
    return events,metrics

def regrid_midi(mid,bpm,speed=1.0):
    """Change the grid, not elapsed performance time; preserve all other messages."""
    import bisect
    from fractions import Fraction
    target=mido.bpm2tempo(bpm)
    speed=Fraction(str(speed))
    if speed<=0:raise ValueError('Velocidad de interpretación inválida.')
    tempos={0:500000};tick=0
    for msg in mido.merge_tracks(mid.tracks):
        tick+=msg.time
        if msg.type=='set_tempo':tempos[tick]=msg.tempo
    starts=sorted(tempos);elapsed=[0]
    for left,right in zip(starts,starts[1:]):
        elapsed.append(elapsed[-1]+(right-left)*tempos[left])
    tpq=mid.ticks_per_beat
    # Finer grid prevents short notes collapsing after rounding.
    new_tpq=min(32760,tpq*4)
    scale=Fraction(new_tpq,tpq)/target/speed
    def mapped(t):
        i=bisect.bisect_right(starts,t)-1
        return round((elapsed[i]+(t-starts[i])*tempos[starts[i]])*scale)
    out=mido.MidiFile(type=mid.type,ticks_per_beat=new_tpq)
    for i,tr in enumerate(mid.tracks):
        dst=mido.MidiTrack();out.tracks.append(dst);tick=last=0
        if i==0:dst.append(mido.MetaMessage('set_tempo',tempo=target,time=0))
        for msg in tr:
            tick+=msg.time
            if msg.type=='set_tempo':continue
            at=mapped(tick);dst.append(msg.copy(time=at-last));last=at
    return out

def tempo_adjust(mid,bpm,source_bpm):
    return regrid_midi(mid,bpm)

def lead_response(a,bounds,source_program,allowed,channel,seed):
    """Orchestrate source fragments as a single-note answering/doubling voice."""
    allowed=set(allowed);n=a['bars'];period=min(n,8);events=[];rows=[]
    origin=[x for x in a['events'] if x[4]==source_program]
    for j,(lo,hi,*_) in enumerate(bounds):
        kind=phase(j,n,period)
        if j<n or (kind=='variación' and j%2==0) or (kind=='reexposición' and j%4<2) or (kind=='desarrollo' and j%2==0) or (kind=='coda' and j%4<2):continue
        k=source_bar(j,n);slo,shi,*_=a['boundaries'][k];group={}
        for st,en,p,v,*_ in origin:
            if slo<=st<shi and (st not in group or p>group[st][2]):group[st]=(st,en,p,v)
        seq=sorted(group.values());high=max((x[2] for x in seq),default=0)
        seq=[x for x in seq if x[2]>=high-12]
        if not seq:continue
        if kind in ('variación','desarrollo','reexposición'):seq=seq[-min(3,len(seq)):]
        ratio=(hi-lo)/(shi-slo)
        for st,en,p,v in seq:
            tick=lo+round((st-slo)*ratio)
            if kind in ('variación','desarrollo'):tick+=round(a['tpq']*.12)
            if tick>=hi:continue
            pool=[q for q in allowed if q%12==p%12]
            if not pool:continue
            pitch=min(pool,key=lambda q:abs(q-(p+12))+.15*abs(q-72))
            dur=max(1,round((en-st)*ratio*(.8 if kind!='clímax' else .92)))
            rows.append([tick,min(hi,tick+dur),pitch,min(82,max(36,v+18+(9 if kind=='clímax' else 0)))])
    rows.sort()
    for i,row in enumerate(rows):
        t,en,p,v=row
        if i+1<len(rows):en=min(en,rows[i+1][0])
        if en>t:events.extend([(t,1,mido.Message('note_on',channel=channel,note=p,velocity=v)),(en,0,mido.Message('note_off',channel=channel,note=p,velocity=0))])
    return events
