import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { BrowserRouter, Route, Routes } from 'react-router-dom'

import AppLayout from './layouts/AppLayout'
import Dashboard from './pages/Dashboard'
import AgentDebugger from './pages/AgentDebugger'
import KnowledgeHub from './pages/KnowledgeHub'
import ModelPlayground from './pages/ModelPlayground'

export default function App() {
  return (
    <ConfigProvider locale={zhCN}>
      <AntApp>
        <BrowserRouter>
          <Routes>
            <Route element={<AppLayout />}>
              <Route index element={<Dashboard />} />
              <Route path="knowledge" element={<KnowledgeHub />} />
              <Route path="llm" element={<ModelPlayground />} />
              <Route path="debugger" element={<AgentDebugger />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AntApp>
    </ConfigProvider>
  )
}
