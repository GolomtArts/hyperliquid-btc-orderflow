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
    if ((sub.subscription.coin ?? sub.subscription.c) !== 'BTC') throw new Error('wrong instrument');
    seen.push(sub.subscription.type);
    if (seen.length === 2) {
      if (!['l2Book,trades','l2,trades'].includes(seen.join(','))) throw new Error('wrong subscriptions');
      this.onmessage({data: JSON.stringify({channel:'subscriptionResponse',data:{}})});
      this.onmessage({data: JSON.stringify({channel:'trades',data:[]})});
      const book = {coin:'BTC',time:1000,levels:[[{px:'10',sz:'1'}],[{px:'11',sz:'2'}]]};
      this.onmessage({data: JSON.stringify(seen[0] === 'l2' ? {channel:'l2',data:{s:book}} : {channel:'l2Book',data:book})});
      setTimeout(() => process.exit(0), 40);
    }
  }
};
