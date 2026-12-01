import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import axios from 'axios';
import { LineChart, Line, XAxis, YAxis, Tooltip, CartesianGrid, ResponsiveContainer } from 'recharts';
import { INVESTMENT_BOXES, localDate, money, toCents, errorMessage } from '../investmentUtils';

const API = `${process.env.REACT_APP_BACKEND_URL}/api/investments`;
const fieldClass = 'w-full border border-gray-300 rounded-lg p-3 bg-white';
const buttonClass = 'rounded-lg bg-amber-700 text-white px-4 py-3 disabled:opacity-50';
const dateLabel = value => value?.split('-').reverse().join('/');
function Field({ label, children }) { return <label className="block space-y-1"><span className="font-medium">{label}</span>{children}</label>; }
const initialForm = () => ({ name: '', institution: '', box: INVESTMENT_BOXES[0], opening_date: new Date(new Date(`${localDate()}T12:00:00Z`).getTime()-86400000).toISOString().slice(0,10), opening_balance: '0', account_id: '', date: localDate(), amount: '', destination: 'box', notes: '', archived: false });

export default function Investimentos() {
  const [range, setRange] = useState({ start: new Date(new Date(`${localDate().slice(0,7)}-01T12:00:00Z`).getTime()-86400000).toISOString().slice(0,10), end: localDate(), box: '' });
  const [report, setReport] = useState(null);
  const [allAccounts, setAllAccounts] = useState([]);
  const [mode, setMode] = useState('');
  const [form, setForm] = useState(initialForm);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [reload, setReload] = useState(0);
  const requestId = useRef(crypto.randomUUID());
  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true); setError('');
      try {
        const [r, a] = await Promise.all([axios.get(`${API}/report`, { params: range }), axios.get(`${API}/accounts`)]);
        if (active) { setReport(r.data); setAllAccounts(a.data); }
      } catch (e) { if (active) { setError(errorMessage(e)); setReport(null); } }
      finally { if (active) setLoading(false); }
    }
    load();
    return () => { active = false; };
  }, [range, reload]);
  const change = e => setForm(f => ({ ...f, [e.target.name]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));
  function open(nextMode, account = null, event = null) {
    requestId.current = crypto.randomUUID();
    setError(''); setNotice(''); setMode(nextMode);
    setForm({ ...initialForm(), account_id: account?.id || allAccounts.find(a => !a.archived)?.id || '',
      ...(account && nextMode === 'accountEdit' ? { name: account.name, institution: account.institution, box: account.box, archived: account.archived,
        opening_date: account.opening_date, opening_balance: String(account.opening_balance_cents / 100) } : {}),
      ...(event ? { event_id: event.id, date: event.date, amount: String(event.amount_cents / 100), destination: event.destination, notes: event.notes } : {}) });
  }
  async function submit(e) {
    e.preventDefault(); if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      if (mode === 'account' || mode === 'accountEdit') {
        const data = { name: form.name, institution: form.institution, opening_date: form.opening_date, opening_balance_cents: toCents(form.opening_balance) };
        if (mode === 'account') await axios.post(`${API}/accounts`, { ...data, box: form.box, request_id: requestId.current });
        else await axios.put(`${API}/accounts/${form.account_id}`, { ...data, archived: form.archived });
      } else if (mode === 'snapshot') {
        await axios.put(`${API}/accounts/${form.account_id}/snapshots/${form.date}`, { date: form.date, balance_cents: toCents(form.amount) });
      } else {
        const data = { date: form.date, amount_cents: toCents(form.amount), notes: form.notes, request_id: requestId.current };
        if (mode === 'depositEdit') await axios.put(`${API}/accounts/${form.account_id}/deposits/${form.event_id}`, data);
        else if (mode === 'withdrawalEdit') await axios.put(`${API}/accounts/${form.account_id}/withdrawals/${form.event_id}`, { ...data, destination: form.destination });
        else await axios.post(`${API}/accounts/${form.account_id}/${mode === 'deposit' ? 'deposits' : 'withdrawals'}`, mode === 'deposit' ? data : { ...data, destination: form.destination });
      }
      setMode(''); setNotice('Registro salvo. Consulte o período desejado para acompanhar o resultado.'); setReload(n => n + 1);
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  async function remove(account, event) {
    if (!window.confirm('Excluir este movimento? Os saldos de fechamento informados continuarão representando o extrato; o resultado do período será recalculado.')) return;
    setBusy(true); setError('');
    try { await axios.delete(`${API}/accounts/${account.id}/${event.kind === 'deposit' ? 'deposits' : 'withdrawals'}/${event.id}`); setReload(n => n + 1); }
    catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  async function removeSnapshot(account, date) {
    if (!window.confirm('Excluir este saldo de fechamento? O relatório poderá ficar sem informação para esta data.')) return;
    setBusy(true); setError('');
    try { await axios.delete(`${API}/accounts/${account.id}/snapshots/${date}`); setReload(n => n+1); }
    catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  const activeAccounts = allAccounts.filter(a => !a.archived);
  return <div className="max-w-6xl mx-auto space-y-6 pb-10">
    <header><h1 className="text-3xl font-bold font-serif">Investimentos</h1><p className="mt-2 text-gray-600">Acompanhe as aplicações das caixas Liberdade Financeira e Longo Prazo. Os saldos são informados por você, conforme o extrato da instituição.</p></header>
    <div className="flex flex-wrap gap-3">
      <button className={buttonClass} disabled={busy} onClick={() => open('account')}>Nova aplicação</button>
      <button className={buttonClass} disabled={busy || !activeAccounts.length} onClick={() => open('deposit')}>Aplicar saldo disponível</button>
      <button className={buttonClass} disabled={busy || !activeAccounts.length} onClick={() => open('withdrawal')}>Registrar resgate</button>
      <button className={buttonClass} disabled={busy || !allAccounts.length} onClick={() => open('snapshot')}>Atualizar saldo</button>
    </div>
    <p className="text-sm text-gray-600">Para destinar dinheiro novo à caixa, use <Link className="underline text-amber-800" to="/lancamentos">Lançamentos</Link> e confirme se aplicou. Para aplicar uma reserva já registrada ou um resgate que voltou à caixa, use “Aplicar saldo disponível”. Isso não cria uma nova despesa.</p>
    {error && <p role="alert" className="bg-red-50 text-red-800 border border-red-200 p-4 rounded-lg">{error} <button className="underline" onClick={() => setReload(n => n+1)}>Atualizar dados</button></p>}
    {notice && <p role="status" className="bg-green-50 text-green-800 p-4 rounded-lg">{notice}</p>}
    {mode && <form onSubmit={submit} className="bg-white shadow rounded-xl p-6 space-y-4">
      <h2 className="text-xl font-bold">{{ account:'Nova aplicação', accountEdit:'Editar aplicação', snapshot:'Saldo de fechamento', deposit:'Aplicar saldo disponível da caixa', depositEdit:'Corrigir aporte de saldo disponível', withdrawal:'Registrar resgate', withdrawalEdit:'Corrigir resgate' }[mode]}</h2>
      {mode.startsWith('account') ? <>
        <div className="grid md:grid-cols-2 gap-4"><Field label="Nome da aplicação"><input name="name" value={form.name} onChange={change} maxLength={100} required className={fieldClass} /></Field><Field label="Instituição (opcional)"><input name="institution" value={form.institution} onChange={change} maxLength={100} className={fieldClass} /></Field></div>
        {mode === 'account' && <Field label="Caixa"><select name="box" value={form.box} onChange={change} className={fieldClass}>{INVESTMENT_BOXES.map(b => <option key={b} value={b}>{b}</option>)}</select></Field>}
        <p className="text-sm text-gray-600">Informe o saldo de fechamento do dia anterior ao primeiro movimento que irá cadastrar. Se já possuía a aplicação, informe o valor do extrato nessa data. O saldo inicial não conta como aporte nem utiliza a renda deste mês.</p>
        <div className="grid md:grid-cols-2 gap-4"><Field label="Data do fechamento inicial"><input type="date" name="opening_date" max={localDate()} value={form.opening_date} onChange={change} required className={fieldClass} /></Field><Field label="Saldo inicial (R$)"><input type="number" min="0" step="0.01" name="opening_balance" value={form.opening_balance} onChange={change} required className={fieldClass} /></Field></div>
        {mode === 'accountEdit' && <label className="flex gap-2"><input type="checkbox" name="archived" checked={form.archived} onChange={change} />Arquivar aplicação (preserva histórico e relatórios)</label>}
      </> : <>
        <Field label="Aplicação"><select name="account_id" value={form.account_id} onChange={change} disabled={mode.endsWith("Edit")} required className={fieldClass}><option value="">Selecione</option>{(mode === 'snapshot' || mode === 'withdrawalEdit' ? allAccounts : activeAccounts).map(a => <option key={a.id} value={a.id}>{a.box} — {a.name}{a.archived ? ' (arquivada)' : ''}</option>)}</select></Field>
        <div className="grid md:grid-cols-2 gap-4"><Field label="Data"><input type="date" name="date" max={localDate()} value={form.date} onChange={change} required className={fieldClass} /></Field><Field label={mode === 'snapshot' ? 'Saldo total no fechamento, conforme extrato (R$)' : 'Valor (R$)'}><input type="number" name="amount" min={mode === 'snapshot' ? '0' : '0.01'} step="0.01" value={form.amount} onChange={change} required className={fieldClass} /></Field></div>
        {mode === 'snapshot' ? <p className="text-sm text-gray-600">É o saldo total da aplicação ao final do dia, após os movimentos. Salvar novamente a mesma data corrige o saldo anterior; não registra depósito. Use sempre o mesmo critério do extrato (por exemplo, saldo líquido para resgate).</p> : <>
          {mode.startsWith('withdrawal') && <Field label="Destino do resgate"><select name="destination" value={form.destination} onChange={change} className={fieldClass}><option value="box">Voltou ao saldo disponível da mesma caixa</option><option value="expense">Foi utilizado para uma despesa</option></select></Field>}
          {mode.startsWith('withdrawal') && form.destination === 'expense' && <p className="text-sm text-gray-600">A despesa será incluída nos gastos do mês e identificada como paga com resgate. Não a registre novamente em Lançamentos.</p>}
          <Field label="Observações (opcional)"><input name="notes" value={form.notes} onChange={change} maxLength={300} className={fieldClass} /></Field>
        </>}
      </>}
      <div className="flex gap-3"><button className={buttonClass} disabled={busy}>{busy ? 'Salvando…' : 'Salvar'}</button><button type="button" className="underline p-3" disabled={busy} onClick={() => setMode('')}>Cancelar</button></div>
    </form>}
    <section className="grid md:grid-cols-2 gap-4" aria-label="Reservas disponíveis nas caixas">{report?.boxes.map(b => <div className="bg-white shadow rounded-xl p-5" key={b.box}><h2 className="font-bold">{b.box}</h2><p className="text-sm mt-2">Disponível fora das aplicações, conforme registros do app</p><p className="text-2xl font-bold">{money(b.available_cents)}</p><p className="text-xs text-gray-500 mt-2">Acumulado de todo o histórico registrado. Não é o saldo bancário nem um valor filtrado pelo período abaixo.</p></div>)}</section>
    <section className="bg-white shadow rounded-xl p-6 space-y-4">
      <h2 className="text-xl font-bold">Acompanhamento por período</h2><p className="text-sm text-gray-600">Comparamos os fechamentos das duas datas e os movimentos após a data inicial até a final, inclusive. Para acompanhar novembro, escolha o fechamento de 31/10 e o de 30/11. Não há atualização automática de cotações.</p>
      <div className="grid md:grid-cols-3 gap-4"><Field label="Fechamento inicial"><input type="date" max={range.end} value={range.start} onChange={e => setRange(r => ({ ...r, start:e.target.value }))} required className={fieldClass} /></Field><Field label="Fechamento final"><input type="date" min={range.start} max={localDate()} value={range.end} onChange={e => setRange(r => ({ ...r, end:e.target.value }))} required className={fieldClass} /></Field><Field label="Caixa do relatório"><select value={range.box} onChange={e => setRange(r => ({ ...r, box:e.target.value }))} className={fieldClass}><option value="">As duas caixas</option>{INVESTMENT_BOXES.map(b => <option key={b} value={b}>{b}</option>)}</select></Field></div>
      {loading ? <p role="status">Carregando investimentos…</p> : report && <>
        <p className="font-semibold">Resultado consolidado: {report.summary.complete ? money(report.summary.result_cents) : 'Informe os saldos das duas datas para todas as aplicações do período.'}</p>
        <p>Rentabilidade estimada consolidada: {report.summary.return_percent == null ? 'Indisponível' : `${report.summary.return_percent.toLocaleString('pt-BR', { minimumFractionDigits:2, maximumFractionDigits:2 })}%`}</p>
        <p className="text-xs text-gray-500">Método Dietz Modificado: considera o tempo de permanência dos aportes e resgates. Não é uma média simples das taxas, não é anualizado e não representa ganho garantido.</p>
      </>}
    </section>
    {!loading && report?.accounts.length === 0 && <p>Nenhuma aplicação cadastrada nesta seleção. Comece em “Nova aplicação”.</p>}
    {!loading && report?.accounts.map(a => <section key={a.id} className="bg-white rounded-xl shadow p-6 space-y-4">
      <div className="flex flex-wrap justify-between gap-3"><div><h2 className="text-xl font-bold">{a.name}{a.archived ? ' · Arquivada' : ''}</h2><p className="text-gray-600">{a.box} {a.institution && `· ${a.institution}`}</p></div><button className="underline text-amber-800" disabled={busy} onClick={() => open('accountEdit', a)}>Editar / arquivar</button></div>
      <p>Último saldo informado: <strong>{money(a.latest_valuation_cents)}</strong> em {dateLabel(a.latest_valuation_date)}.</p>
      {a.has_unvalued_movements && <p className="text-sm text-amber-900">Saldo após os movimentos posteriores: {money(a.tracked_balance_cents)}. Não inclui rendimentos posteriores à última atualização.</p>}
      <dl className="grid grid-cols-2 lg:grid-cols-3 gap-4">{[['Saldo inicial do período',a.initial_balance_cents],['Aportes no período',a.deposits_cents],['Resgates no período',a.withdrawals_cents],['Saldo final do período',a.final_balance_cents],['Resultado do período',a.result_cents]].map(([title,value]) => <div key={title} className="bg-gray-50 rounded p-3"><dt className="text-sm">{title}</dt><dd className={`font-bold ${title==='Resultado do período' && value<0 ? 'text-red-700' : ''}`}>{money(value)}</dd></div>)}<div className="bg-gray-50 rounded p-3"><dt className="text-sm">Rentabilidade estimada</dt><dd className="font-bold">{a.return_percent == null ? 'Indisponível' : `${a.return_percent.toLocaleString('pt-BR', { minimumFractionDigits:2, maximumFractionDigits:2 })}%`}</dd></div></dl>
      {a.warning && <p className="text-amber-900 text-sm">{a.warning}</p>}
      <details><summary className="cursor-pointer font-semibold">Evolução dos saldos informados</summary><p className="text-xs text-gray-600 my-3">O gráfico inclui aportes e resgates no patrimônio. Os pontos são saldos informados, sem interpolação de datas ausentes; não é um gráfico de rentabilidade.</p>
        <div className="h-56 min-w-0"><ResponsiveContainer width="100%" height="100%"><LineChart data={a.snapshots.filter(p => p.date >= range.start && p.date <= range.end)}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="date" tickFormatter={dateLabel} /><YAxis tickFormatter={n => money(n)} width={100}/><Tooltip formatter={n => money(n)} labelFormatter={dateLabel}/><Line name="Saldo informado" type="linear" dataKey="balance_cents" stroke="#b45309" strokeWidth={2} dot isAnimationActive={false}/></LineChart></ResponsiveContainer></div>
        <ul className="text-sm">{a.snapshots.map(p => <li key={p.date}>{dateLabel(p.date)} — {money(p.balance_cents)}{p.date===a.opening_date ? ' (saldo inicial)' : <button className="underline text-red-700 ml-3" disabled={busy} onClick={() => removeSnapshot(a,p.date)}>Excluir saldo</button>}</li>)}</ul>
      </details>
      <details><summary className="cursor-pointer font-semibold">Histórico de aportes e resgates</summary><div className="overflow-x-auto"><table className="w-full text-sm mt-3"><thead><tr><th className="text-left p-2">Data</th><th className="text-left">Movimento</th><th className="text-left">Valor</th><th className="text-left">Origem / destino</th><th>Ações</th></tr></thead><tbody>{a.events.map(e => <tr key={e.id} className="border-t"><td className="p-2">{dateLabel(e.date)}</td><td>{e.kind==='deposit' ? 'Aporte' : 'Resgate'}</td><td>{money(e.amount_cents)}</td><td>{e.source==='transaction' ? 'Lançamento vinculado' : e.kind==='deposit' ? 'Saldo disponível da caixa' : e.destination==='box' ? 'Voltou à caixa' : 'Despesa paga com resgate'}</td><td className="p-2 space-x-3">{e.source==='transaction' ? <Link className="underline" to={`/lancamentos?edit=${e.id}&month=${Number(e.date.slice(5,7))}&year=${e.date.slice(0,4)}`}>Editar lançamento</Link> : <><button className="underline" disabled={busy} onClick={() => open(e.kind==='withdrawal' ? 'withdrawalEdit' : 'depositEdit',a,e)}>Corrigir</button><button className="underline text-red-700" disabled={busy} onClick={() => remove(a,e)}>Excluir</button></>}</td></tr>)}</tbody></table></div></details>
    </section>)}
  </div>;
}
