export const INVESTMENT_BOXES = ['Liberdade Financeira', 'Longo Prazo'];
export const localDate = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Cuiaba', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
export const money = value => value == null ? 'Sem saldo informado' : (value / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
export function toCents(value) {
  const text = String(value).trim().replace(',', '.');
  if (!/^\d+(\.\d{1,2})?$/.test(text)) throw new Error('Informe um valor com até duas casas decimais.');
  const [whole, fraction = ''] = text.split('.');
  const amount = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  if (!Number.isSafeInteger(amount) || amount > 1e14) throw new Error('Valor acima do limite permitido.');
  return amount;
}
export const years = () => Array.from({ length: Math.max(3, new Date().getFullYear() - 2024 + 3) }, (_, i) => 2024 + i);
export const errorMessage = error => typeof error.response?.data?.detail === 'string' ? error.response.data.detail : error.message === 'Network Error' ? 'Não foi possível conectar. Tente novamente.' : 'Confira os campos e tente novamente. Se a conexão falhou, repita o mesmo envio.';
