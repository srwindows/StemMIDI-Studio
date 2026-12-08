"""Gain staging for temporary synthesized MIDI audition only (not export)."""
import math
import subprocess
import re

def audition_filter(peak_db,rms_db):
    """Conservative boost to -15 dBFS RMS, at most 8 dB short-transient peak limiting.
    Peak ceiling -1.5 dBFS; no dynamic processing for already loud files
    unless necessary to avoid clipping in conversion to PCM16.
    """
    if not math.isfinite(peak_db) or not math.isfinite(rms_db):return 0.,"anull"
    desired=max(0.,min(24.,-15.-rms_db))
    gain=min(desired,-1.5-peak_db+8.)
    if gain<0:gain=-1.5-peak_db
    limit=10**(-1.5/20)
    filters=f"volume={gain:.5f}dB"
    if peak_db+gain>-1.5+.001:
        filters+=f",alimiter=limit={limit:.8f}:attack=5:release=60:level=false:latency=true"
    return gain,filters

def measure(path,ffmpeg):
    """Measure float source without an int16 conversion that hides overload."""
    cmd=[ffmpeg,"-nostdin","-hide_banner","-i",str(path),"-af",
         "astats=metadata=0:reset=0","-f","null","-"]
    p=subprocess.run(cmd,capture_output=True,text=True,timeout=20)
    if p.returncode:raise ValueError("No se pudo medir el MIDI sintetizado")
    overall=p.stderr.rsplit("Overall",1)[-1]
    def field(name):
        match=re.search(name+r":\s*(-inf|inf|[-+\d.eE]+)",overall)
        if not match:raise ValueError("Medición de audio incompleta")
        return float(match.group(1))
    return field("Peak level dB"),field("RMS level dB")
