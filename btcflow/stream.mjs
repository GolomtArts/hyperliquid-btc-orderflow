// Node 22 supplies the WebSocket client. Each process represents one connection.
import { Depth } from './l2.mjs';
import { once } from 'node:events';
import { createInterface } from 'node:readline';

const network = process.argv[2];
const urls = {
  mainnet: 'wss://api.hyperliquid.xyz/ws',
  testnet: 'wss://api.hyperliquid-testnet.xyz/ws',
};
if (!Object.hasOwn(urls, network)) throw new Error('Unsupported network');
const ws = new WebSocket(urls[network]);
const depth = new Depth();
let lastBook = Date.now();
let queued = 0;
let writes = Promise.resolve();
ws.onopen = () => {
  for (const subscription of [{type:'l2', c:'BTC'}, {type:'trades', coin:'BTC'}]) {
    ws.send(JSON.stringify({method:'subscribe', subscription}));
  }
};
function stop(reason) {
  console.error(reason);
  process.exit(1);
}
ws.onmessage = ({data}) => {
  const received = Date.now();
  const msg = JSON.parse(data);
  if (msg.channel === 'error') stop('Exchange subscription error');
  if (!['l2', 'trades'].includes(msg.channel)) return;
  if (msg.channel === 'l2') {
    try {
      msg.data = depth.update(msg.data);
    } catch (err) {
      stop('BTC depth resync: ' + err.message);
      return;
    }
    msg.channel = 'l2Book';
    lastBook = received;
  }
  if (++queued > 2000) stop('Output too slow; reconnecting');
  const line = JSON.stringify({received, channel: msg.channel, data: msg.data}) + '\n';
  writes = writes.then(async () => {
    if (!process.stdout.write(line)) await once(process.stdout, 'drain');
    queued--;
  }).catch(() => stop('Output closed'));
};
ws.onerror = () => stop('WebSocket connection failed');
ws.onclose = () => stop('WebSocket closed');
setInterval(() => {
  if (Date.now() - lastBook > 15000) stop('Book timeout');
  if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({method:'ping'}));
}, 5000).unref();
// Parent closes this pipe when stopping or crashing.
createInterface({input: process.stdin}).on('close', () => process.exit(0));
