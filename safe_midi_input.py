"""macOS MIDI input without Python callbacks inside CoreMIDI.

RtMidi native queue mode avoids MIDIPortDispose waiting for a Python
callback while the caller owns the GIL. Poll and release on one worker.
"""
import sys, threading, queue, logging

def install():
    if sys.platform != "darwin":
        return
    import mido.backends.rtmidi as backend
    if getattr(backend.Input, "_stem_safe", False):
        return
    from mido import Message
    from mido.ports import BaseInput
    class SafeInput(BaseInput):
        _stem_safe = True
        def _open(self, client_name=None, virtual=False, api=None, callback=None, **kwargs):
            self._stop_input = threading.Event()
            self._queue_input = queue.Queue()
            self._callback_input = callback
            self._native_closed = threading.Event()
            rt = backend.rtmidi.MidiIn(name=client_name, rtapi=backend._get_api_id(api), queue_size_limit=4096)
            try:
                self.api = backend._api_to_name[rt.get_current_api()]
                self._device_type = "RtMidi/" + self.api
                self.name = backend._open_port(rt, self.name, client_name=client_name, virtual=virtual, api=self.api)
                rt.ignore_types(False, False, True)
            except BaseException:
                rt.delete()
                raise
            self._input_thread = threading.Thread(target=self._reader, args=(rt,), name="StemMIDI-native-input", daemon=True)
            self._input_thread.start()

        @property
        def callback(self):
            return self._callback_input
        @callback.setter
        def callback(self, func):
            self._callback_input = func

        def _reader(self, rt):
            try:
                while not self._stop_input.is_set():
                    packet = rt.get_message()
                    if packet is None:
                        self._stop_input.wait(.001)
                        continue
                    try:
                        msg = Message.from_bytes(packet[0])
                    except ValueError:
                        continue
                    if self._stop_input.is_set():
                        break
                    cb = self._callback_input
                    if cb is None:
                        self._queue_input.put(msg)
                    else:
                        try:
                            cb(msg)
                        except Exception:
                            logging.exception("Error en receptor MIDI")
            except Exception:
                if not self._stop_input.is_set():
                    logging.exception("Error en entrada MIDI")
            finally:
                try:
                    rt.close_port()
                finally:
                    try:
                        rt.delete()
                    finally:
                        self._native_closed.set()

        def poll(self):
            try:
                return self._queue_input.get_nowait()
            except queue.Empty:
                return None

        def receive(self, block=True):
            if not block:
                return self.poll()
            while not self._stop_input.is_set():
                try:
                    return self._queue_input.get(timeout=.05)
                except queue.Empty:
                    pass
            raise OSError("MIDI input closed")

        def _close(self):
            self._callback_input = None
            self._stop_input.set()
            if threading.current_thread() is not self._input_thread:
                self._native_closed.wait(.05)

    backend.Input = SafeInput
