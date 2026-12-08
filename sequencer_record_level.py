"""Non-destructive PCM gain parity between newly recorded MIDI and playback."""
import math
from pathlib import Path
from types import SimpleNamespace
import numpy as np
# Keep the normal imported multitrack mix unchanged.
DEFAULT_TRACK_VOLUME=.75
PLAYBACK_SYNTH_GAIN=.20
MONITOR_SYNTH_GAIN=.35
DEFAULT_MONITOR_GAIN_DB=18
MIN_RECORD_GAIN=2.*10**(DEFAULT_MONITOR_GAIN_DB/20)*MONITOR_SYNTH_GAIN/PLAYBACK_SYNTH_GAIN
RECORD_BOOST_DB=12
MAX_RECORD_GAIN=10**(60/20)
LEGACY_MAX_RECORD_GAIN=24.*10**(DEFAULT_MONITOR_GAIN_DB/20)*MONITOR_SYNTH_GAIN/PLAYBACK_SYNTH_GAIN
def valid_gain(value):
    try:g=float(value)
    except (ValueError,TypeError):return 1.
    return max(1.,min(MAX_RECORD_GAIN,g)) if math.isfinite(g) else 1.
def from_monitor(monitor):
    stream=monitor.stream
    base=float(getattr(monitor,'calibrated_base',getattr(stream,'base',2.)))
    return valid_gain(base*10**((DEFAULT_MONITOR_GAIN_DB+RECORD_BOOST_DB)/20)*MONITOR_SYNTH_GAIN/PLAYBACK_SYNTH_GAIN)
def master_gain(percent):
    return (max(0.,min(100.,float(percent)))/100.)**2
def monitor_base(gain):
    return valid_gain(gain)*PLAYBACK_SYNTH_GAIN/MONITOR_SYNTH_GAIN
def measure(path,bank,program,rate=48000):
    from preview_midi_live import MidiAudition
    from native_midi_audio import calibration
    synth=MidiAudition.make_bank(Path(path),rate)
    try:
        base=calibration(synth,rate,9 if bank==128 else 0,synth[3],bank,program)
        return valid_gain(base*10**((DEFAULT_MONITOR_GAIN_DB+RECORD_BOOST_DB)/20)*MONITOR_SYNTH_GAIN/PLAYBACK_SYNTH_GAIN)
    finally:MidiAudition.dispose(synth)
def limiter(rate):
    from director_soundfont import DirectorDSP,DEFAULT
    return DirectorDSP(SimpleNamespace(values=dict(DEFAULT,gain=0,ceiling=-1)),rate)
def apply_lane(lane,level,processor):
    # FluidSynth lane layout is 2 x frames; the DSP accepts interleaved PCM.
    pcm=np.ascontiguousarray(lane.T)
    pcm*=level
    processor.process(pcm)
    lane[:]=pcm.T
