import { useEffect, useState } from 'react'
import {
  fetchMonthlyRevenue, fetchRegionBreakdown, fetchTopProducts,
  fetchMomGrowth, fetchForecast, fetchAnomalies, downloadPDF,
} from '../../api/client'
import {
  MonthlyRevenueChart, RegionChart, TopProductsChart,
  MomGrowthChart, ForecastChart,
} from './Charts'
import { TrendingUp, Globe, Package, BarChart2, Activity, Download, AlertTriangle } from 'lucide-react'
import { useAuth } from '../../context/AuthContext'

function ChartCard({ title, icon: Icon, children, loading, error, badge }) {
  return (
    <div className="card flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Icon className="w-4 h-4 text-blue-400" />
          <h3 className="font-medium text-slate-200 text-sm">{title}</h3>
          {badge && <span className="text-xs bg-amber-900/40 text-amber-400 border border-amber-800 px-2 py-0.5 rounded-full">{badge}</span>}
        </div>
      </div>
      {loading ? (
        <div className="h-48 flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
        </div>
      ) : error ? (
        <div className="h-48 flex items-center justify-center">
          <p className="text-red-400 text-sm">{error}</p>
        </div>
      ) : children}
    </div>
  )
}

function AnomalyPanel({ anomalies }) {
  if (!anomalies?.length) return null
  return (
    <div className="card border-amber-800/50 bg-amber-900/10">
      <div className="flex items-center gap-2 mb-3">
        <AlertTriangle className="w-4 h-4 text-amber-400" />
        <h3 className="text-sm font-medium text-amber-300">Revenue Anomalies Detected</h3>
        <span className="text-xs text-slate-400">(Z-score &gt; 2.0)</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-slate-400 border-b border-slate-800">
              <th className="text-left py-2 pr-4">Month</th>
              <th className="text-right pr-4">Revenue</th>
              <th className="text-right pr-4">Expected</th>
              <th className="text-right pr-4">Z-Score</th>
              <th className="text-right">Type</th>
            </tr>
          </thead>
          <tbody>
            {anomalies.map((a) => (
              <tr key={a.month} className="border-b border-slate-800/50">
                <td className="py-2 pr-4 font-mono text-slate-300">{a.month}</td>
                <td className="text-right pr-4 text-slate-200">${a.revenue.toLocaleString()}</td>
                <td className="text-right pr-4 text-slate-400">${a.rolling_mean.toLocaleString()}</td>
                <td className="text-right pr-4 font-mono text-slate-300">{a.z_score.toFixed(2)}</td>
                <td className="text-right">
                  <span className={a.direction === 'spike' ? 'badge-positive' : 'badge-negative'}>
                    {a.direction === 'spike' ? '▲ spike' : '▼ drop'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function Dashboard() {
  const { role } = useAuth()
  const [monthlyData, setMonthlyData] = useState([])
  const [regionData, setRegionData]   = useState([])
  const [productData, setProductData] = useState([])
  const [momData, setMomData]         = useState([])
  const [forecast, setForecast]       = useState(null)
  const [anomalies, setAnomalies]     = useState([])

  const [loading, setLoading] = useState({})
  const [errors, setErrors]   = useState({})
  const [pdfLoading, setPdfLoading] = useState(false)

  const load = (key, fn, setter) => {
    setLoading((p) => ({ ...p, [key]: true }))
    fn()
      .then(setter)
      .catch(() => setErrors((p) => ({ ...p, [key]: 'Failed to load' })))
      .finally(() => setLoading((p) => ({ ...p, [key]: false })))
  }

  useEffect(() => {
    load('monthly',  fetchMonthlyRevenue,  setMonthlyData)
    load('region',   fetchRegionBreakdown, setRegionData)
    load('products', fetchTopProducts,     setProductData)
    load('mom',      fetchMomGrowth,       setMomData)
    load('forecast', () => fetchForecast(6), (d) => setForecast(d?.data || []))
    load('anomalies', () => fetchAnomalies(2.0), (d) => setAnomalies(d?.anomalies || []))
  }, [])

  const handlePDF = async () => {
    setPdfLoading(true)
    try { await downloadPDF() } catch { alert('PDF export failed') } finally { setPdfLoading(false) }
  }

  return (
    <div className="space-y-5">
      {/* Toolbar */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-white">Sales Overview</h1>
          <p className="text-sm text-slate-400">Superstore dataset · All time</p>
        </div>
        {role === 'admin' && (
          <button onClick={handlePDF} disabled={pdfLoading} className="btn-secondary flex items-center gap-2 text-sm">
            <Download className="w-4 h-4" />
            {pdfLoading ? 'Generating…' : 'Export PDF'}
          </button>
        )}
      </div>

      {/* Anomaly panel */}
      <AnomalyPanel anomalies={anomalies} />

      {/* Charts grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <ChartCard title="Monthly Revenue" icon={TrendingUp} loading={loading.monthly} error={errors.monthly}>
          <MonthlyRevenueChart data={monthlyData} />
        </ChartCard>

        <ChartCard title="MoM Growth %" icon={Activity} loading={loading.mom} error={errors.mom}>
          <MomGrowthChart data={momData} />
        </ChartCard>

        <ChartCard title="Sales by Region" icon={Globe} loading={loading.region} error={errors.region}>
          <RegionChart data={regionData} />
        </ChartCard>

        <ChartCard title="Top 10 Products" icon={Package} loading={loading.products} error={errors.products}>
          <TopProductsChart data={productData} />
        </ChartCard>
      </div>

      {/* Forecast — full width */}
      <ChartCard
        title="Revenue Forecast (Prophet)"
        icon={BarChart2}
        loading={loading.forecast}
        error={errors.forecast}
        badge="ML"
      >
        {forecast && <ForecastChart data={forecast} />}
        <p className="text-xs text-slate-500 mt-2">
          Solid line is historical revenue. Dashed line is the next 6 months from Prophet. Shaded band is the 80% confidence range.
        </p>
      </ChartCard>
    </div>
  )
}
