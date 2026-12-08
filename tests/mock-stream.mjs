// Drives the production transport without an exchange account or a network socket.
const seen = [];
globalThis.WebSocket = class {
  static OPEN = 1;
  readyState = 1;
  constructor(url) {
    if (url !== 'wss://api.hyperliquid-testnet.xyz/ws') throw new Error('wrong endpoint');
    setImmediate(() => this.onopen());
  }
  send(raw) {
    const sub = JSON.parse(raw);
    if (sub.method === 'ping') return;
    if (sub.subscription.coin !== 'BTC') throw new Error('wrong instrument');
    seen.push(sub.subscription.type);
    if (seen.length === 2) {
      if (seen.join(',') !== 'l2Book,trades') throw new Error('wrong subscriptions');
      this.onmessage({data: JSON.stringify({channel:'subscriptionResponse',data:{}})});
      this.onmessage({data: JSON.stringify({channel:'trades',data:[]})});
      this.onmessage({data: JSON.stringify({channel:'l2Book',data:{coin:'BTC'}})});
      setTimeout(() => process.exit(0), 40);
    }
  }
};
