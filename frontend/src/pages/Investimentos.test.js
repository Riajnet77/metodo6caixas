import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import axios from 'axios';
import Investimentos from './Investimentos';
jest.mock('react-router-dom', () => {
  global.TextEncoder=require('util').TextEncoder;global.TextDecoder=require('util').TextDecoder;
  return require('../../node_modules/react-router/dist/development/index.js');
});
jest.mock('axios', () => ({ get:jest.fn(),post:jest.fn(),put:jest.fn(),delete:jest.fn() }));
jest.mock('recharts', () => ({ ResponsiveContainer:({children})=><div>{children}</div>,LineChart:()=>null,Line:()=>null,XAxis:()=>null,YAxis:()=>null,Tooltip:()=>null,CartesianGrid:()=>null }));
let container,root;
const account={id:'account-a',name:'CDB A',box:'Liberdade Financeira',institution:'Banco',archived:false,opening_date:'2026-10-31',opening_balance_cents:100000};
const report={accounts:[{...account,events:[],snapshots:[{date:'2026-10-31',balance_cents:100000}],initial_balance_cents:null,final_balance_cents:null,deposits_cents:0,withdrawals_cents:0,result_cents:null,return_percent:null,latest_valuation_date:'2026-10-31',latest_valuation_cents:100000,warning:'Informe os saldos'}],boxes:[{box:'Liberdade Financeira',available_cents:20000}],summary:{complete:false,return_percent:null}};
beforeEach(()=>{
 global.IS_REACT_ACT_ENVIRONMENT=true;
 Object.defineProperty(global,'crypto',{configurable:true,value:{randomUUID:()=> 'request-unique-1234'}});
 container=document.createElement('div');document.body.appendChild(container);root=createRoot(container);
 axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/accounts')?[account]:report}));
});
afterEach(()=>{act(()=>root.unmount());container.remove();jest.clearAllMocks();});
async function render(){await act(async()=>{root.render(<MemoryRouter><Investimentos/></MemoryRouter>);});}
async function click(text){await act(async()=>{[...container.querySelectorAll('button')].find(b=>b.textContent===text).click();});}
async function amount(value){const input=container.querySelector('input[name="amount"]');await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,value);input.dispatchEvent(new Event('input',{bubbles:true}));});}
async function submit(){await act(async()=>{container.querySelector('form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));});}
test('missing valuations are explicit and direct source-entry link is available',async()=>{
 await render();expect(container.textContent).toContain('Informe os saldos das duas datas');
 expect(container.textContent).toContain('Sem saldo informado');expect(container.querySelector('a[href="/lancamentos"]')).not.toBeNull();
});
test('deposit sends integer cents and retries keep the same idempotency key',async()=>{
 axios.post.mockRejectedValue({response:{data:{detail:'Conexão indisponível'}}});
 await render();await click('Aplicar saldo disponível');await amount('123.45');await submit();await submit();
 expect(axios.post).toHaveBeenCalledTimes(2);
 const first=axios.post.mock.calls[0];expect(first[0]).toContain('/account-a/deposits');expect(first[1].amount_cents).toBe(12345);
 expect(first[1].request_id).toBe(axios.post.mock.calls[1][1].request_id);
 expect(container.textContent).toContain('Conexão indisponível');
});
test('a snapshot saves an absolute closing balance instead of posting another deposit',async()=>{
 axios.put.mockResolvedValue({data:{status:'saved'}});
 await render();await click('Atualizar saldo');await amount('1100.20');await submit();
 expect(axios.put.mock.calls[0][0]).toContain('/snapshots/');expect(axios.put.mock.calls[0][1].balance_cents).toBe(110020);
 expect(axios.post).not.toHaveBeenCalled();
});
