"""Local publication history only. No YouTube eligibility prediction."""
import hashlib,json,subprocess
from .lab import KINDS,episodes

def inspect_file(path,kind):
    if not path.is_file():raise ValueError('Нет файла')
    raw=subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,codec_name,width,height,duration','-of','json',str(path)],timeout=30)
    info=json.loads(raw)
    streams={s['codec_type']:s for s in info['streams']}
    v=streams.get('video',{});a=streams.get('audio',{})
    duration=float(info['format']['duration'])
    if (v.get('width'),v.get('height'))!=((1280,720) if kind=='film' else (720,1280)) or v.get('codec_name')!='h264' or a.get('codec_name')!='aac':
        raise ValueError('Проверь формат MP4 и звук')
    allowed=[180] if kind=='film' else [20] if kind in KINDS else [10,15,30] if kind=='race' else [12]
    if not any(abs(duration-s)<.15 for s in allowed) or any(abs(float(s.get('duration',0))-duration)>.25 for s in (v,a)):
        raise ValueError('Проверь длительность и звуковую дорожку')
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def conflicts(c,key,kind,seed,digest):
    if c.execute("SELECT 1 FROM media_hash WHERE digest=? AND id!=? AND id IN (SELECT id FROM clips WHERE state IN ('upload','sending','sent','check'))",(digest,key)).fetchone():
        raise ValueError('Этот файл уже отправлен или в очереди')
    related=[]
    for old,n in c.execute("SELECT kind,seed FROM clips WHERE state IN ('upload','sending','sent','check') AND id!=?",(key,)):
        if kind in KINDS and old in KINDS:
            overlap=set(episodes(kind,seed))&set(episodes(old,n))
            if overlap:related.append('Общих опытов с выпуском '+old+' — '+str(len(overlap)))
        elif old==kind:related.append('Этот формат уже использовался')
    return sorted(set(related))
