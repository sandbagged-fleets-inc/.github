"""Deterministic, dependency-free bundle of the fixed local modules."""
from pathlib import Path
p = Path(__file__).resolve().parent
avatar = (p/'avatars.mjs').read_text().replace('export const avatarData','const avatarData',1).replace('export const orgLogo','const orgLogo',1)
upload = (p/'upload.mjs').read_text().replace('export const UPLOAD_PATH','const UPLOAD_PATH',1).replace('export async function handleAggregateUpload','async function handleAggregateUpload',1)
freshness = (p/'freshness.mjs').read_text()
for old, new in (
    ('export const FRESHNESS_PATH', 'const FRESHNESS_PATH'),
    ('export const FRESHNESS_KV_KEY', 'const FRESHNESS_KV_KEY'),
    ('export function isFreshnessEnabled', 'function isFreshnessEnabled'),
    ('export async function canonicalAggregateHash', 'async function canonicalAggregateHash'),
    ('export function sumSnapshotEvents', 'function sumSnapshotEvents'),
    ('export function validateFreshness', 'function validateFreshness'),
    ('export async function verifyBearerSecret', 'async function verifyBearerSecret'),
    ('export async function handleFreshnessHeartbeat', 'async function handleFreshnessHeartbeat'),
    ('export async function resolveSnapshotFreshness', 'async function resolveSnapshotFreshness'),
):
    if freshness.count(old) != 1:
        raise RuntimeError(f'Missing export: {old}')
    freshness = freshness.replace(old, new, 1)
worker = (p/'worker.mjs').read_text()
for declaration in (
    "import { avatarData, orgLogo } from './avatars.mjs';",
    "import { handleAggregateUpload, UPLOAD_PATH } from './upload.mjs';",
    "import { FRESHNESS_KV_KEY, FRESHNESS_PATH, handleFreshnessHeartbeat, isFreshnessEnabled, resolveSnapshotFreshness } from './freshness.mjs';",
):
    if worker.count(declaration) != 1:
        raise RuntimeError(f'Missing import: {declaration}')
    worker = worker.replace(declaration, '', 1)
if 'export ' in avatar or 'export ' in upload or 'export ' in freshness:
    raise RuntimeError('Unexpected export left in bundled module')
result=(
    avatar
    + '\nconst {handleAggregateUpload, UPLOAD_PATH} = (()=>{\n' + upload + '\nreturn {handleAggregateUpload,UPLOAD_PATH};\n})();\n'
    + '\nconst {FRESHNESS_KV_KEY, FRESHNESS_PATH, handleFreshnessHeartbeat, isFreshnessEnabled, resolveSnapshotFreshness} = (()=>{\n'
    + freshness
    + '\nreturn {FRESHNESS_KV_KEY,FRESHNESS_PATH,handleFreshnessHeartbeat,isFreshnessEnabled,resolveSnapshotFreshness};\n})();\n'
    + worker
)
(p/'dist/worker.js').write_text(result)
