"""One short WAV from stdin. Does not create audio files."""
import sys,wave,io
from pathlib import Path
import numpy as np
import sherpa_onnx
folder=Path.home()/'.local/share/pilens/voice'
with wave.open(io.BytesIO(sys.stdin.buffer.read(520000))) as w:
    raw=w.readframes(240000)
    if w.getsampwidth()!=2 or w.getnchannels()!=1 or w.getframerate()!=16000:raise ValueError('WAV format')
samples=np.frombuffer(raw,dtype='<i2').astype('float32')/32768
if samples.size<3200 or np.abs(samples).max()<0.005:sys.exit(0)
asr=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(folder/'model.int8.onnx'),tokens=str(folder/'tokens.txt'),num_threads=3,use_itn=True)
stream=asr.create_stream()
stream.accept_waveform(16000,samples)
asr.decode_stream(stream)
print(stream.result.text.strip())
