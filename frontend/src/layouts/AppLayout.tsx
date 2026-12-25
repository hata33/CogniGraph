import { ApartmentOutlined, AppstoreOutlined, BugOutlined, CloudUploadOutlined, BarChartOutlined, ExperimentOutlined } from '@ant-design/icons'
import { Alert, Badge, Layout, Menu, Tag, Typography, theme } from 'antd'
import { useEffect } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

import { useAppStore } from '../stores/useAppStore'

// 后续阶段的模块：先占位，点击提示「规划中」
const PLANNED = ['RAG Engine']

export default function AppLayout() {
  const {
    token: { colorBgContainer },
  } = theme.useToken()
  const location = useLocation()
  const healthy = useAppStore((s) => s.healthy)

  useEffect(() => {
    useAppStore.getState().checkHealth()
    useAppStore.getState().loadModels()
    const timer = window.setInterval(() => useAppStore.getState().checkHealth(), 15000)
    return () => window.clearInterval(timer)
  }, [])

  const activeKey = '/' + (location.pathname.split('/')[1] ?? '')

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Layout.Sider width={232} theme="light">
        <div style={{ padding: '20px 20px 12px' }}>
          <Typography.Title level={4} style={{ margin: 0 }}>
            CogniGraph
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Understand · Reason · Execute
          </Typography.Text>
        </div>
        <Menu
          mode="inline"
          selectedKeys={[activeKey]}
          items={[
            { key: '/', icon: <AppstoreOutlined />, label: <NavLink to="/">总览</NavLink> },
            {
              key: '/knowledge',
              icon: <CloudUploadOutlined />,
              label: <NavLink to="/knowledge">知识资产中心</NavLink>,
            },
            {
              key: '/llm',
              icon: <ExperimentOutlined />,
              label: <NavLink to="/llm">LLM Gateway</NavLink>,
            },
            {
              key: '/debugger',
              icon: <BugOutlined />,
              label: <NavLink to="/debugger">Agent Debugger</NavLink>,
            },
            {
              key: '/ontology',
              icon: <ApartmentOutlined />,
              label: <NavLink to="/ontology">Ontology Studio</NavLink>,
            },
            {
              key: '/eval',
              icon: <BarChartOutlined />,
              label: <NavLink to="/eval">Evaluation Lab</NavLink>,
            },
            {
              type: 'divider',
            },
            ...PLANNED.map((name) => ({
              key: `planned-${name}`,
              icon: <Badge status="default" />,
              label: (
                <Typography.Text type="secondary">
                  {name} <Tag style={{ marginLeft: 6 }}>规划中</Tag>
                </Typography.Text>
              ),
            })),
          ]}
        />
      </Layout.Sider>
      <Layout>
        <Layout.Content
          style={{
            padding: 24,
            background: colorBgContainer,
            overflow: 'auto',
            maxHeight: '100vh',
          }}
        >
          {healthy === false && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message="无法连接后端"
              description="请确认后端已在 8000 端口启动（backend 目录执行 uv run uvicorn app.main:app --reload）。"
            />
          )}
          <Outlet />
        </Layout.Content>
      </Layout>
    </Layout>
  )
}
