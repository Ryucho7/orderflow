// Node 22 이상. 기존 .env와 분리된 실습 전용 비밀값을 만들고 같은 프로젝트만 조작한다.
import { randomBytes } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { parseEnv } from 'node:util';
import { resolve } from 'node:path';

const cwd = fileURLToPath(new URL('../', import.meta.url));
const file = resolve(cwd, '.env.lab');
if (!existsSync(file)) {
    const keys = ['DEMO_KEY','DB_PASSWORD','LEDGER_KEY','LEDGER_PASSWORD','JWT_SECRET'];
    const values = keys.map(name => name + '=' + randomBytes(32).toString(name === 'JWT_SECRET' ? 'base64' : 'hex'));
    writeFileSync(file, [...values, 'ORDERFLOW_PORT=18108', ''].join('\n'), {flag:'wx', mode:0o600});
}
const env = parseEnv(readFileSync(file, 'utf8'));
export const api = 'http://127.0.0.1:' + env.ORDERFLOW_PORT + '/api';
export const operator = env.DEMO_KEY;

// 전용 프로젝트를 고정해 기본 데모 DB와 볼륨을 보호한다. SQL은 표준 입력으로만 보낸다.
export function compose(args, input) {
    return execFileSync('docker', ['compose','-p','orderflow-lab','--env-file','.env.lab',
        '-f','compose.yaml','-f','compose.lab.yaml', ...args], {
        cwd, env: {...process.env, ...env}, encoding:'utf8', input,
        stdio: input == null ? 'inherit' : ['pipe','pipe','pipe']
    });
}
export function sql(statement, ledger=false) {
    const db = ledger ? 'ledger' : 'orderflow';
    return compose(['exec','-T',ledger ? 'ledger-db':'db','psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U',db],statement).trim();
}
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
    const actions = {up:['up','-d','--build','--wait','--wait-timeout','240'], down:['down'], ps:['ps']};
    if (!Object.hasOwn(actions,process.argv[2])) throw Error('node scripts/lab.mjs up | ps | down');
    compose(actions[process.argv[2]]);
}
