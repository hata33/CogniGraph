import { App as AntApp, ConfigProvider } from 'antd'
import enUS from 'antd/locale/en_US'
import zhCN from 'antd/locale/zh_CN'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { useEffect } from 'react'

import { useLocaleStore } from './i18n'
import { useThemeStore } from './stores/useThemeStore'
import { themeConfigFor } from './theme'

import AppLayout from './layouts/AppLayout'
import SupervisorStudio from './pages/SupervisorStudio'
import Dashboard from './pages/Dashboard'
import AgentDebugger from './pages/AgentDebugger'
import EvaluationLab from './pages/EvaluationLab'
import RiskReview from './pages/RiskReview'
import KnowledgeHub from './pages/KnowledgeHub'
import ModelPlayground from './pages/ModelPlayground'
import OntologyStudio from './pages/OntologyStudio'
import RagPlayground from './pages/RagPlayground'
import CapabilityStudio from './pages/CapabilityStudio'

export default function App() {
  const locale = useLocaleStore((s) => s.locale)
  const mode = useThemeStore((s) => s.mode)
  useEffect(() => {
    document.body.dataset.theme = mode
  }, [mode])
  return (
    <ConfigProvider locale={locale === 'zh' ? zhCN : enUS} theme={themeConfigFor(mode)}>
      <AntApp>
        <BrowserRouter>
          <Routes>
            <Route element={<AppLayout />}>
              <Route index element={<Dashboard />} />
              <Route path="knowledge" element={<KnowledgeHub />} />
              <Route path="llm" element={<ModelPlayground />} />
              <Route path="supervisor" element={<SupervisorStudio />} />
              <Route path="debugger" element={<AgentDebugger />} />
              <Route path="eval" element={<EvaluationLab />} />
              <Route path="risk" element={<RiskReview />} />
              <Route path="ontology" element={<OntologyStudio />} />
              <Route path="capabilities" element={<CapabilityStudio />} />
              <Route path="rag" element={<RagPlayground />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AntApp>
    </ConfigProvider>
  )
}
