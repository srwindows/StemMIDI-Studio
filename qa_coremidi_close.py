"""Stress real CoreMIDI endpoint disposal while MIDI data is arriving."""
import time, threading, queue, statistics, uuid
import mido
from safe_midi_input import install

def run():
    install()
    durations=[]; delays=[]; total=0
    for i in range(60):
        name="StemMIDI QA " + uuid.uuid4().hex[:12]
        received=queue.Queue()
        p=mido.open_input(name,virtual=True,callback=lambda msg:received.put((time.monotonic(),msg)))
        out=mido.open_output(name)
        stop=threading.Event()
        try:
            for j in range(8):
                stamp=time.monotonic()
                out.send(mido.Message("note_on", note=60+j, velocity=90))
                t,msg=received.get(timeout=2)
                assert msg.note==60+j and msg.velocity==90, msg
                delays.append(t-stamp);total+=1
            def send():
                while not stop.is_set():
                    for n in (60,64,67,72):
                        out.send(mido.Message("note_on",note=n,velocity=90))
                        out.send(mido.Message("note_off",note=n,velocity=0))
                    stop.wait(.001)
            thread=threading.Thread(target=send,daemon=True)
            thread.start()
            time.sleep(.007)
            t=time.monotonic();p.close();durations.append(time.monotonic()-t)
            assert p._native_closed.wait(1), "native MIDI port release stalled"
            stop.set();thread.join(1);assert not thread.is_alive()
        finally:
            stop.set();p.close();out.close()
    assert max(durations)<.2, max(durations)
    print("COREMIDI_CLOSE_STRESS_OK",len(durations),total,"max_close_ms",round(max(durations)*1000,2),"median_midi_ms",round(statistics.median(delays)*1000,2),flush=True)
    # Polling clients remain compatible and preserve message order.
    name="StemMIDI QA poll "+uuid.uuid4().hex[:10]
    with mido.open_input(name,virtual=True) as p, mido.open_output(name) as out:
        out.send(mido.Message("control_change",control=64,value=127))
        msg=p.receive();assert msg.control==64 and msg.value==127
    assert p._native_closed.wait(1)
    print("COREMIDI_POLL_OK",flush=True)

if __name__=="__main__":
    run()
