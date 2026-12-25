"""Deterministic, dependency-free bundle of the three fixed local modules."""
from pathlib import Path
p = Path(__file__).resolve().parent
avatar = (p/'avatars.mjs').read_text().replace('export const avatarData','const avatarData',1).replace('export const orgLogo','const orgLogo',1)
upload = (p/'upload.mjs').read_text().replace('export const UPLOAD_PATH','const UPLOAD_PATH',1).replace('export async function handleAggregateUpload','async function handleAggregateUpload',1)
worker = (p/'worker.mjs').read_text()
for declaration in ("import { avatarData, orgLogo } from './avatars.mjs';", "import { handleAggregateUpload, UPLOAD_PATH } from './upload.mjs';"):
    assert worker.count(declaration)==1
    worker=worker.replace(declaration,'',1)
assert 'export ' not in avatar and 'export ' not in upload
result=avatar+'\nconst {handleAggregateUpload, UPLOAD_PATH} = (()=>{\n'+upload+'\nreturn {handleAggregateUpload,UPLOAD_PATH};\n})();\n'+worker
(p/'dist/worker.js').write_text(result)
