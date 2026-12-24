import json
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
os.environ['LOAD_MODELS'] = '0'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.config import Settings, ROOT
with tempfile.TemporaryDirectory() as temp:
    data = Path(temp)
    for name in ('demo_doctors.csv', 'provided_model_labels.json'):
        shutil.copy(ROOT / 'backend/data' / name, data / name)
    settings = replace(Settings.from_env(), load_models=False, model_dir=Path('/missing-trained-model'),
                       data_dir=data, google_places_api_key='', google_maps_browser_key='', appointments_mode='csv')
    with TestClient(create_app(settings)) as client:
        for line in sys.stdin:
            try:
                request = json.loads(line)
                response = client.request(request['method'], request['path'],
                                          content=request.get('body'), headers=request.get('headers'))
                reply = {'id': request['id'], 'status': response.status_code, 'data': response.json()}
                print(json.dumps(reply), flush=True)
            except Exception as error:
                print(json.dumps({'id': request.get('id'), 'error': str(error)}), flush=True)
