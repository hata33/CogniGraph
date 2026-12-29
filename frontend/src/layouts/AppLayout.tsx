import { ApartmentOutlined, AppstoreOutlined, BarChartOutlined, BugOutlined, CloudUploadOutlined, ExperimentOutlined, GlobalOutlined, SafetyCertificateOutlined, SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Layout, Menu, Typography, theme } from 'antd'
import { useEffect } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

import { useLocaleStore, useT } from '../i18n'
import { useAppStore } from '../stores/useAppStore'

// 后续阶段的模块：先占位，点击提示「规划中」


export default function AppLayout() {
  const {
    token: { colorBgContainer },
  } = theme.useToken()
  const location = useLocation()
  const healthy = useAppStore((s) => s.healthy)
  const { t, locale } = useT()
  const setLocale = useLocaleStore((s) => s.setLocale)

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
        <div style={{ padding: '20px 20px 12px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Typography.Title level={4} style={{ margin: 0 }}>
            CogniGraph
          </Typography.Title>
          <Button
            size="small"
            type="text"
            icon={<GlobalOutlined />}
            onClick={() => setLocale(locale === 'zh' ? 'en' : 'zh')}
            title={locale === 'zh' ? 'Switch to English' : '切换到中文'}
          >
            {locale === 'zh' ? 'EN' : '中'}
          </Button>
        </div>
        <Typography.Text type="secondary" style={{ fontSize: 12, padding: '0 20px' }}>
          Understand · Reason · Execute
        </Typography.Text>
        <Menu
          mode="inline"
          selectedKeys={[activeKey]}
          items={[
            { key: '/', icon: <AppstoreOutlined />, label: <NavLink to="/">{t('menu.overview')}</NavLink> },
            {
              key: '/knowledge',
              icon: <CloudUploadOutlined />,
              label: <NavLink to="/knowledge">{t('menu.knowledge')}</NavLink>,
            },
            {
              key: '/llm',
              icon: <ExperimentOutlined />,
              label: <NavLink to="/llm">{t('menu.llm')}</NavLink>,
            },
            {
              key: '/supervisor',
              icon: <ApartmentOutlined />,
              label: <NavLink to="/supervisor">{t('menu.supervisor')}</NavLink>,
            },
            {
              key: '/debugger',
              icon: <BugOutlined />,
              label: <NavLink to="/debugger">{t('menu.debugger')}</NavLink>,
            },
            {
              key: '/ontology',
              icon: <ApartmentOutlined />,
              label: <NavLink to="/ontology">{t('menu.ontology')}</NavLink>,
            },
            {
              key: '/eval',
              icon: <BarChartOutlined />,
              label: <NavLink to="/eval">{t('menu.eval')}</NavLink>,
            },
            {
              key: '/risk',
              icon: <SafetyCertificateOutlined />,
              label: <NavLink to="/risk">{t('menu.risk')}</NavLink>,
            },
            {
              key: '/rag',
              icon: <SearchOutlined />,
              label: <NavLink to="/rag">{t('menu.rag')}</NavLink>,
            },
            {
              type: 'divider',
            },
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
