import { years } from '../investmentUtils';
import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { Save, RefreshCw, Calendar } from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

const CATEGORY_INFO = {
  'Viver': {
    emoji: '🏠',
    cor: 'blue',
    explicacao: 'Tudo que você precisa para viver: aluguel/financiamento, alimentação, mercado, transporte, contas de água, luz, gás, internet, celular, plano de saúde, academia, medicamentos, farmácia, diarista, pet (ração, vet, banho), escola, creche, uniforme e material escolar.',
    dica: 'Se seus gastos de sobrevivência passam de 50%, você está vivendo acima das suas posses. Revise o que é necessidade real e o que é conforto excessivo.'
  },
  'Liberdade Financeira': {
    emoji: '📈',
    cor: 'green',
    explicacao: 'Invista em você primeiro! Este dinheiro vai para: poupança, Tesouro Direto, CDB, fundos de investimento, ações, previdência privada, fundos imobiliários. O objetivo é fazer o dinheiro trabalhar por você.',
    dica: 'Nunca toque neste dinheiro para gastos pessoais. Ele trabalha por você enquanto você dorme. Comece com qualquer valor — o hábito importa mais que o montante.'
  },
  'Longo Prazo': {
    emoji: '🎯',
    cor: 'purple',
    explicacao: 'Reserva para sonhos grandes e previsíveis: entrada do imóvel próprio, troca de veículo, reforma da casa, viagem dos sonhos, festa de formatura, casamento, aposentadoria antecipada.',
    dica: 'Diferente de investimento — este dinheiro SERÁ gasto, mas em algo planejado e importante. Defina o sonho, calcule o valor e o prazo.'
  },
  'Educação': {
    emoji: '📚',
    cor: 'amber',
    explicacao: 'Invista no seu crescimento: cursos online, pós-graduação, MBA, idiomas (inglês, espanhol), certificações profissionais, livros, workshops, treinamentos, mentorias, congressos e eventos da sua área.',
    dica: 'Conhecimento é o único ativo que ninguém pode tirar de você. Quem investe em educação tende a ganhar mais. Este é o melhor ROI que existe.'
  },
  'Doação': {
    emoji: '❤️',
    cor: 'rose',
    explicacao: 'Dízimo, ofertas para igrejas, doações para projetos sociais, ONGs, ajudar família ou amigos em necessidade, cestas básicas, contribuições para causas que você acredita.',
    dica: 'É dando que se recebe. Quem é generoso atrai abundância — lei universal e bíblica. Se estiver endividado, priorize quitar as dívidas antes de retomar as doações.'
  },
  'Lazer': {
    emoji: '🎉',
    cor: 'cyan',
    explicacao: 'Gaste COM VOCÊ sem culpa! Restaurantes, delivery, cinema, teatro, shows, streaming (Netflix, Spotify, Disney+), roupas e calçados, salão de beleza, barbearia, hobbies, viagens curtas, games, esportes recreativos.',
    dica: 'Este dinheiro é para aproveitar a vida! Gastar aqui não é errado — é necessário para manter o equilíbrio e a saúde mental. Viva o presente com consciência.'
  },
};

const Configuracoes = () => {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [selectedMonth, setSelectedMonth] = useState(new Date().getMonth() + 1);
  const [selectedYear, setSelectedYear] = useState(new Date().getFullYear());
  const [expandedCategory, setExpandedCategory] = useState(null);

  useEffect(() => {
    fetchSettings();
  }, [selectedMonth, selectedYear]);

  const fetchSettings = async () => {
    try {
      setLoading(true);
      const response = await axios.get(`${API}/settings?month=${selectedMonth}&year=${selectedYear}`);
      setSettings(response.data);
    } catch (error) {
      console.error('Erro ao buscar configurações:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    try {
      setSaving(true);
      await axios.put(`${API}/settings?month=${selectedMonth}&year=${selectedYear}`, {
        monthly_income: settings.monthly_income,
        extra_income: settings.extra_income,
        categories: settings.categories
      });
      setMessage('✅ Configurações salvas com sucesso!');
      setTimeout(() => setMessage(''), 3000);
      fetchSettings();
    } catch (error) {
      console.error('Erro ao salvar configurações:', error);
      setMessage('❌ Erro ao salvar configurações');
    } finally {
      setSaving(false);
    }
  };

  const handleCategoryChange = (index, field, value) => {
    const updatedCategories = [...settings.categories];
    updatedCategories[index][field] = field === 'ideal_percentage' ? parseFloat(value) : value;
    setSettings({ ...settings, categories: updatedCategories });
  };

  const totalPercentage = settings?.categories.reduce((sum, cat) => sum + cat.ideal_percentage, 0) || 0;

  const months = [
    'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
    'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'
  ];

  const getColorClasses = (cor) => {
    const map = {
      blue: { bg: 'bg-blue-50', border: 'border-blue-200', text: 'text-blue-700', badge: 'bg-blue-100 text-blue-700' },
      green: { bg: 'bg-green-50', border: 'border-green-200', text: 'text-green-700', badge: 'bg-green-100 text-green-700' },
      purple: { bg: 'bg-purple-50', border: 'border-purple-200', text: 'text-purple-700', badge: 'bg-purple-100 text-purple-700' },
      amber: { bg: 'bg-amber-50', border: 'border-amber-200', text: 'text-amber-700', badge: 'bg-amber-100 text-amber-700' },
      rose: { bg: 'bg-rose-50', border: 'border-rose-200', text: 'text-rose-700', badge: 'bg-rose-100 text-rose-700' },
      cyan: { bg: 'bg-cyan-50', border: 'border-cyan-200', text: 'text-cyan-700', badge: 'bg-cyan-100 text-cyan-700' },
    };
    return map[cor] || map.blue;
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-amber-500 mx-auto mb-4"></div>
          <p className="text-gray-600">Carregando...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto" data-testid="configuracoes-page">
      {/* Header */}
      <div className="mb-8">
        <h1 className="text-3xl font-bold text-gray-900 mb-2 font-serif">Configurações Financeiras</h1>
        <p className="text-gray-600">Defina sua renda mensal e extra para cada mês</p>
      </div>

      {/* Month/Year Selector */}
      <div className="bg-white rounded-xl p-6 shadow-lg mb-6">
        <div className="flex items-center gap-2 mb-4">
          <Calendar className="w-5 h-5 text-amber-600" />
          <h2 className="text-xl font-bold text-gray-900">Selecione o Mês</h2>
        </div>
        <div className="flex gap-4">
          <select
            value={selectedMonth}
            onChange={(e) => setSelectedMonth(Number(e.target.value))}
            className="flex-1 px-4 py-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
            data-testid="month-selector"
          >
            {months.map((month, index) => (
              <option key={index} value={index + 1}>{month}</option>
            ))}
          </select>
          <select
            value={selectedYear}
            onChange={(e) => setSelectedYear(Number(e.target.value))}
            className="px-4 py-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
            data-testid="year-selector"
          >
            {years().map(year => (
              <option key={year} value={year}>{year}</option>
            ))}
          </select>
        </div>
      </div>

      {/* Message */}
      {message && (
        <div className={`mb-6 p-4 rounded-lg ${
          message.includes('✅') ? 'bg-green-50 text-green-700 border border-green-200' : 'bg-red-50 text-red-700 border border-red-200'
        }`}>
          {message}
        </div>
      )}

      {/* Income Section */}
      <div className="bg-white rounded-xl p-6 shadow-lg mb-6">
        <h2 className="text-xl font-bold text-gray-900 mb-4">Configuração de Renda</h2>
        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Renda Mensal (Fixa)</label>
            <div className="flex items-center gap-4">
              <span className="text-gray-700 font-medium">R$</span>
              <input
                type="number"
                value={settings?.monthly_income || ''}
                onChange={(e) => setSettings({ ...settings, monthly_income: parseFloat(e.target.value) || 0 })}
                placeholder="Digite sua renda mensal"
                className="flex-1 px-4 py-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent text-lg"
                placeholder="5000.00"
                step="0.01"
                data-testid="monthly-income-input"
              />
            </div>
            <p className="text-sm text-gray-500 mt-1">💡 Salário fixo mensal</p>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Renda Extra (Variável)</label>
            <div className="flex items-center gap-4">
              <span className="text-gray-700 font-medium">R$</span>
              <input
                type="number"
                value={settings?.extra_income || ''}
                onChange={(e) => setSettings({ ...settings, extra_income: parseFloat(e.target.value) || 0 })}
                placeholder="Digite sua renda extra"
                className="flex-1 px-4 py-3 border border-amber-300 rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent text-lg bg-amber-50"
                placeholder="0.00"
                step="0.01"
                data-testid="extra-income-input"
              />
            </div>
            <p className="text-sm text-gray-500 mt-1">💰 Freelance, bônus, comissões</p>
          </div>

          <div className="pt-4 border-t border-gray-200">
            <div className="flex justify-between items-center p-4 bg-gradient-to-r from-green-50 to-emerald-50 rounded-lg border-2 border-green-200">
              <span className="text-lg font-bold text-gray-900">Renda Total</span>
              <span className="text-2xl font-bold text-green-700">
                R$ {((settings?.monthly_income || 0) + (settings?.extra_income || 0)).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
              </span>
            </div>
            <p className="text-sm text-gray-500 mt-2 text-center">✅ Este valor será usado para calcular os percentuais ideais</p>
          </div>
        </div>
      </div>

      {/* Categories Section */}
      <div className="bg-white rounded-xl p-6 shadow-lg mb-6">
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-xl font-bold text-gray-900">Categorias e Percentuais</h2>
          <div className={`px-4 py-2 rounded-lg font-semibold ${
            Math.abs(totalPercentage - 100) < 0.01 ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'
          }`}>
            Total: {totalPercentage.toFixed(0)}%
          </div>
        </div>
        <p className="text-sm text-gray-500 mb-6">
          Clique em cada categoria para ver o que ela significa e como usar corretamente.
        </p>

        <div className="space-y-4">
          {settings?.categories.map((category, index) => {
            const totalIncome = (settings.monthly_income || 0) + (settings.extra_income || 0);
            const idealAmount = (totalIncome * category.ideal_percentage) / 100;
            const info = CATEGORY_INFO[category.name] || { emoji: '💰', cor: 'blue', explicacao: category.description, dica: '' };
            const colors = getColorClasses(info.cor);
            const isExpanded = expandedCategory === index;

            return (
              <div key={index} className={`border-2 rounded-xl overflow-hidden ${colors.border}`}>
                {/* Cabeçalho clicável */}
                <button
                  onClick={() => setExpandedCategory(isExpanded ? null : index)}
                  className={`w-full p-4 flex items-center justify-between ${colors.bg} hover:opacity-90 transition-all`}
                >
                  <div className="flex items-center gap-3">
                    <span className="text-2xl">{info.emoji}</span>
                    <div className="text-left">
                      <p className={`font-bold text-lg ${colors.text}`}>{category.name}</p>
                      <p className="text-sm text-gray-600">
                        {category.ideal_percentage}% — R$ {idealAmount.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
                      </p>
                    </div>
                  </div>
                  <span className="text-gray-400 text-sm">{isExpanded ? '▲ fechar' : '▼ ver detalhes'}</span>
                </button>

                {/* Explicação expandida */}
                {isExpanded && (
                  <div className="p-4 bg-white border-t border-gray-100">
                    <div className={`p-3 rounded-lg ${colors.bg} mb-4`}>
                      <p className={`text-sm font-semibold ${colors.text} mb-1`}>📋 O que entra aqui:</p>
                      <p className="text-sm text-gray-700">{info.explicacao}</p>
                    </div>
                    <div className="p-3 rounded-lg bg-yellow-50 border border-yellow-200 mb-4">
                      <p className="text-sm font-semibold text-yellow-700 mb-1">💡 Dica:</p>
                      <p className="text-sm text-gray-700">{info.dica}</p>
                    </div>

                    <div className="grid md:grid-cols-3 gap-4">
                      <div>
                        <label className="block text-sm font-medium text-gray-700 mb-1">Nome</label>
                        <input
                          type="text"
                          value={category.name}
                          onChange={(e) => handleCategoryChange(index, 'name', e.target.value)}
                          className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-amber-500"
                          data-testid={`category-name-${index}`}
                        />
                      </div>
                      <div>
                        <label className="block text-sm font-medium text-gray-700 mb-1">Percentual (%)</label>
                        <input
                          type="number"
                          value={category.ideal_percentage}
                          onChange={(e) => handleCategoryChange(index, 'ideal_percentage', e.target.value)}
                          className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-amber-500"
                          step="0.1"
                          min="0"
                          max="100"
                          data-testid={`category-percentage-${index}`}
                        />
                      </div>
                      <div>
                        <label className="block text-sm font-medium text-gray-700 mb-1">Valor Ideal (R$)</label>
                        <input
                          type="text"
                          value={`R$ ${idealAmount.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}`}
                          disabled
                          className="w-full px-3 py-2 border border-gray-200 rounded-lg bg-gray-50 text-gray-700"
                        />
                      </div>
                    </div>
                    <div className="mt-3">
                      <label className="block text-sm font-medium text-gray-700 mb-1">Descrição personalizada</label>
                      <input
                        type="text"
                        value={category.description}
                        onChange={(e) => handleCategoryChange(index, 'description', e.target.value)}
                        className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-amber-500 text-sm"
                        placeholder="Ex: Moradia, alimentação, transporte"
                        data-testid={`category-description-${index}`}
                      />
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {Math.abs(totalPercentage - 100) >= 0.01 && (
          <div className="mt-4 p-4 bg-yellow-50 border border-yellow-200 rounded-lg">
            <p className="text-yellow-700 text-sm">
              ⚠️ A soma dos percentuais deve ser 100%. Ajuste os valores para continuar.
            </p>
          </div>
        )}
      </div>

      {/* Biblical Reference */}
      <div className="bg-gradient-to-r from-blue-50 to-indigo-50 rounded-xl p-6 mb-6 border border-blue-100">
        <p className="text-center text-gray-700 italic font-serif">
          "Ao SENHOR pertence a terra e tudo o que nela existe,<br />
          o mundo e os que nele vivem."
        </p>
        <p className="text-center text-sm text-blue-600 font-semibold mt-2">Salmos 24:1</p>
        <p className="text-center text-sm text-gray-600 mt-2">
          Lembre-se: você é um administrador, não o dono. Gerencie com sabedoria!
        </p>
      </div>

      {/* Save Button */}
      <div className="flex gap-4">
        <button
          onClick={handleSave}
          disabled={saving || Math.abs(totalPercentage - 100) >= 0.01}
          className="flex-1 flex items-center justify-center gap-2 px-6 py-3 bg-gradient-to-r from-amber-500 to-yellow-500 text-white font-semibold rounded-lg shadow-lg hover:shadow-xl disabled:opacity-50 disabled:cursor-not-allowed transform hover:-translate-y-1 transition-all"
          data-testid="save-settings-button"
        >
          {saving ? (
            <>
              <RefreshCw className="w-5 h-5 animate-spin" />
              Salvando...
            </>
          ) : (
            <>
              <Save className="w-5 h-5" />
              Salvar Configurações
            </>
          )}
        </button>
      </div>
    </div>
  );
};

export default Configuracoes;
