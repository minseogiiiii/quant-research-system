/* Synthetic only. Stable dual L2 books and ongoing valid heartbeats. */
import fs from 'node:fs';
if(process.env.SOAK_TEST_FIXTURE!=='1')throw Error('SYNTHETIC_ONLY');
const products=['BTC-USD','ETH-USD'];
const fault=process.env.Q292_SYNTHETIC_FAULT??'';
if(!['','duplicate','within_envelope','sequence','heartbeat','eth_stale','open_twice','open_twice_late','open_during_send','send_throws','count_cap'].includes(fault))throw Error('BAD_FIXTURE_FAULT');
let sockets=0;
const levels=n=>Array.from({length:10},(_,i)=>({
 side:'bid',price_level:String(n-i),new_quantity:String(i+1),event_time:'2026-01-01T00:00:00Z'
})).concat(Array.from({length:10},(_,i)=>({
 side:'offer',price_level:String(n+1+i),new_quantity:String(i+1),event_time:'2026-01-01T00:00:00Z'
})));
class Fixture {
 constructor(url){
  if(url!=='wss://advanced-trade-ws.coinbase.com')throw Error('BAD_ENDPOINT');
  this.events={};this.sent=0;this.seq=0;this.closed=false;this.timer=null;
  this.index=sockets++;this.faulted=false;
  setImmediate(()=>this.fire('open',{}));
 }
 addEventListener(k,fn){(this.events[k]??=[]).push(fn);}
 fire(k,v){for(const fn of this.events[k]??[])fn(v);}
 emit(channel,events){
  if(!this.closed)this.fire('message',{data:JSON.stringify({
   channel,events,sequence_num:this.seq++,timestamp:new Date().toISOString()
  })});
 }
 send(raw){
  const m=JSON.parse(raw);
  if(m.type!=='subscribe'||!['level2','market_trades','heartbeats'].includes(m.channel))
   throw Error('UNSAFE_SUBSCRIBE');
  if(['open_twice','open_twice_late','open_during_send','send_throws'].includes(fault)){
   fs.appendFileSync('synthetic-send-attempts',m.channel+'\n');
   if(fault==='open_during_send'&&m.channel==='level2'&&!this.faulted){
    this.faulted=true;this.fire('open',{});
   }
   if(fault==='send_throws'&&m.channel==='market_trades')
    throw Error('FIXTURE_PRIVATE_SEND_ERROR');
  }
  if(++this.sent!==3)return;
  if(fault==='count_cap'){
   let attempted=0;
   const batch=()=>{
    const through=Math.min(attempted+48,200_001);
    while(!this.closed&&attempted<through){
     attempted++;
     this.emit('heartbeats',[{heartbeat_counter:attempted}]);
    }
    if(this.closed||attempted===200_001){
     fs.writeFileSync('synthetic-count-attempts',String(attempted),{flag:'wx'});
    }else this.timer=setTimeout(batch,4);
   };
   this.timer=setTimeout(batch,4);
   return;
  }
  setTimeout(()=>{
   if(this.closed)return;
   const initial=products.map((product_id,i)=>({
    product_id,type:'snapshot',updates:levels(100*(i+1))
   }));
   if(fault==='within_envelope'&&fs.existsSync('inject_fault')){
    this.emit('l2_data',[...initial,initial[1]]);
    return;
   }
   this.emit('l2_data',initial);
   if(fault==='open_twice')this.fire('open',{});
   this.emit('subscriptions',[{subscriptions:{
    level2:products,market_trades:products,heartbeats:['heartbeats']
   }}]);
   let hb=0;
   const tick=()=>{
    const inject=this.index===0&&!this.faulted&&fault!==''&&fs.existsSync('inject_fault');
    if(inject)this.faulted=true;
    if(inject&&fault==='duplicate'){
      this.emit('l2_data',[{product_id:'ETH-USD',type:'snapshot',updates:levels(200)}]);
      return;
    }
    if(inject&&fault==='open_twice_late'){
      this.fire('open',{});
      return;
    }
    if(inject&&fault==='sequence')this.seq++;
    if(!(this.index===0&&fault==='heartbeat'&&this.faulted)){
      this.emit('heartbeats',[{heartbeat_counter:++hb}]);
    }
    this.emit('l2_data',products.flatMap((product_id,i)=>((fault==='eth_stale'&&
      this.faulted&&product_id==='ETH-USD')?[]:[{
     product_id,type:'update',updates:[{
      side:'bid',price_level:String(100*(i+1)),new_quantity:'1',event_time:'2026-01-01T00:00:00Z'
     }]
    }])));
   };
   // The callback can close the socket synchronously during the first tick.
   tick();if(!this.closed)this.timer=setInterval(tick,250);
  },25);
 }
 close(){
  if(fault==='open_during_send')fs.appendFileSync('synthetic-close-attempts','close\n');
  if(this.closed)return;this.closed=true;clearInterval(this.timer);
  this.fire('close',{code:1000,wasClean:true});
 }
}
globalThis.WebSocket=Fixture;
