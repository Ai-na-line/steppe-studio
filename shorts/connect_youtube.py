"""Run on your own computer with a Google Desktop OAuth client."""
import os
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import AuthorizedSession

root=Path(__file__).resolve().parent
flow=InstalledAppFlow.from_client_secrets_file(str(root/'client_secret.json'),
    scopes=['https://www.googleapis.com/auth/youtube.upload','https://www.googleapis.com/auth/youtube.readonly'],
    autogenerate_code_verifier=True)
creds=flow.run_local_server(host='127.0.0.1',port=0,prompt='consent',access_type='offline',authorization_prompt_message=None)
if not creds.refresh_token:raise SystemExit('Нет разрешения на фоновую загрузку')
r=AuthorizedSession(creds).get('https://www.googleapis.com/youtube/v3/channels',params={'mine':'true','part':'snippet'},timeout=30)
r.raise_for_status()
items=r.json()['items']
if len(items)!=1:raise SystemExit('Выберите один канал YouTube')
channel=items[0]
print(channel['snippet']['title'],channel['id'])
if input('Для подключения этого канала введите YES: ')!='YES':raise SystemExit()
values=dict(YT_CLIENT_ID=creds.client_id,YT_CLIENT_SECRET=creds.client_secret,YT_REFRESH_TOKEN=creds.refresh_token,YT_CHANNEL_ID=channel['id'])
with os.fdopen(os.open(root/'youtube.env',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:
    for k,v in values.items():print(k+'='+v,file=f)
print('youtube.env создан. Храните файл в секрете.')
