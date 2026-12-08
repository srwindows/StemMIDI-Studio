"""Offline, real SF2 PCM parity and non-destructive multitrack gain regression."""
import math,ctypes as C
import numpy as np
def run():
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([])
    from soundfont_catalog import system_soundfont
    from preview_midi_live import MidiAudition
    from native_midi_audio import calibration,NativeDSP
    from director_soundfont import DEFAULT
    from sequencer_live_audio import NativeLanes,LiveSequencerAudio
    from sequencer_record_level import measure,apply_lane,limiter,valid_gain,master_gain,monitor_base,RECORD_BOOST_DB
    from types import SimpleNamespace
    from mido import Message
    path=system_soundfont();rate=48000
    bank=MidiAudition.make_bank(path,rate);lib,_,s,fid=bank
    lanes=NativeLanes((str(path),),16)
    try:
        base=calibration(bank,rate,0,fid,0,0);gain=measure(path,0,0,rate)
        print('RECORD_GAIN_DB',20*math.log10(gain),flush=True)
        for velocity in (40,65,90):
            lib.fluid_synth_system_reset(s);lib.fluid_synth_program_select(s,0,fid,0,0)
            lanes.reset();lanes.lib.fluid_synth_program_select(lanes.synth,0,lanes.fonts[str(path)],0,0)
            lib.fluid_synth_noteon(s,0,60,velocity);lanes.lib.fluid_synth_noteon(lanes.synth,0,60,velocity)
            monitor=NativeDSP(SimpleNamespace(values=dict(DEFAULT,gain=0)),rate,monitor_base(gain));processor=limiter(rate)
            reference=[];old=[];matched=[]
            for _ in range(8):
                a=np.zeros((1024,2),np.float32);MidiAudition.render(a,0,len(a),lib,s);monitor.process(a)
                lane=lanes.render(1024)[0].copy();old.append(lane.copy());apply_lane(lane,gain,processor)
                reference.append(a);matched.append(lane.T.copy())
            rms=lambda x:float(np.sqrt(np.mean(np.asarray(x)**2)))
            r,o,m=rms(reference),rms(old),rms(matched)
            error=20*math.log10(m/r)
            print('RECORD_LEVEL',velocity,'monitor',r,'old',o,'matched',m,'delta_dB',error,flush=True)
            assert abs(error)<1.5,(velocity,error)
            assert m>o*8
            assert np.max(np.abs(matched))>.45,(velocity,float(np.max(np.abs(matched))))
            assert np.max(np.abs(matched))<=10**(-1/20)+1e-6
        # Independent synth banks, shared calibration and DSP; no artificial boost.
        replay_bank=MidiAudition.make_bank(path,rate)
        try:
            rlib,_,rs,rfid=replay_bank
            lbase=calibration(bank,rate,0,fid,0,0,recording=True)
            rbase=calibration(replay_bank,rate,0,rfid,0,0,recording=True)
            peaks=[]
            for velocity in (35,50,80,90):
                outputs=[]
                for ll,ss,ff,bb in ((lib,s,fid,lbase),(rlib,rs,rfid,rbase)):
                    ll.fluid_synth_system_reset(ss);ll.fluid_synth_program_select(ss,0,ff,0,0);ll.fluid_synth_noteon(ss,0,60,velocity)
                    raw=np.zeros((8192,2),np.float32);MidiAudition.render(raw,0,len(raw),ll,ss)
                    NativeDSP(SimpleNamespace(values=dict(DEFAULT)),rate,bb).process(raw)
                    outputs.append(raw)
                x,y=outputs;error=20*math.log10(rms(x)/rms(y))
                peak=float(np.max(abs(x)));peaks.append(peak)
                assert abs(error)<1.5,(velocity,error)
                assert peak<=10**(-1/20)+1e-6
                print('DIRECTOR_RECORD_LEVEL',velocity,peak,error,flush=True)
            assert all(a<b for a,b in zip(peaks,peaks[1:])),peaks
        finally:MidiAudition.dispose(replay_bank)
        print('DIRECTOR_RECORD_PARITY_OK',flush=True)
    finally:lanes.close();MidiAudition.dispose(bank)
    # Actual callback, separated lane meters. Imported track retains its exact level.
    a=LiveSequencerAudio();a._playing=True;a._paused=False;a._buffered=True;a._end_frame=999999
    a._lanes=[('0',0,str(path),0,0),('1',1,str(path),0,0)]
    a._mix={'0':(1.,0.),'1':(1.,0.)};a._record_gains={'1':gain};a._record_limiters={'1':limiter(rate)};a._record_master_limiter=limiter(rate)
    n=2048;pcm=np.empty((2,2,n),np.float32);pcm[0]=.10;pcm[1]=.015
    a._pcm_queue.put((a._generation,pcm.copy(),0,n,[]));out=np.zeros((n,2),np.float32)
    a._callback(out,n,None,None);levels=a.levels()
    assert abs(levels['0'][2]-.10)<1e-6,levels
    assert levels['1'][2]>.25 and np.max(abs(out))<=10**(-1/20)+1e-6,levels
    assert abs(valid_gain(float('nan'))-1)<1e-8
    print('RECORD_LEVEL_PARITY_OK',levels,flush=True)
    a._mix["1"]=(.25,0.)
    a._pcm_queue.put((a._generation,pcm.copy(),n,2*n,[]));a._callback(out,n,None,None)
    assert a.levels()["1"][2] < levels["1"][2]*.4, a.levels()
    # Overloaded mixer: the master only attenuates the protected sum.
    values=(0,3,10,25,50,75,100)
    peaks=[]
    a._mix["1"]=(1.,0.)
    for percent in values:
        a._record_limiters={'1':limiter(rate)};a._record_master_limiter=limiter(rate)
        a._master_volume=master_gain(percent)
        a._pcm_queue.put((a._generation,pcm.copy(),0,n,[]));a._callback(out,n,None,None)
        peaks.append(float(np.max(np.abs(out))))
    assert peaks[0]==0 and all(b>a for a,b in zip(peaks,peaks[1:])),peaks
    assert all(abs(peak-peaks[-1]*master_gain(percent))<1e-6 for percent,peak in zip(values,peaks)),peaks
    print('MASTER_AUDIO_TAPER_OK',list(zip(values,peaks)),flush=True)
    a._playing=False
