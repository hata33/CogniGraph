import {
  ApartmentOutlined,
  AppstoreOutlined,
  BarChartOutlined,
  BugOutlined,
  ClusterOutlined,
  CloudUploadOutlined,
  ExperimentOutlined,
  GlobalOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  SunOutlined,
  MoonOutlined,
} from '@ant-design/icons'
import { Alert, Button, Layout, Menu, Tooltip, Typography, theme } from 'antd'
import { useEffect } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

import { useLocaleStore, useT } from '../i18n'
import { useAppStore } from '../stores/useAppStore'
import { useThemeStore } from '../stores/useThemeStore'

export default function AppLayout() {
  const {
    token: { colorBgContainer, colorBgLayout, colorBorderSecondary, colorTextSecondary, colorSuccess, colorError },
  } = theme.useToken()
  const location = useLocation()
  const healthy = useAppStore((s) => s.healthy)
  const { t, locale } = useT()
  const setLocale = useLocaleStore((s) => s.setLocale)
  const mode = useThemeStore((s) => s.mode)
  const toggleMode = useThemeStore((s) => s.toggleMode)

  useEffect(() => {
    useAppStore.getState().checkHealth()
    useAppStore.getState().loadModels()
    const timer = window.setInterval(() => useAppStore.getState().checkHealth(), 15000)
    return () => window.clearInterval(timer)
  }, [])

  const activeKey = '/' + (location.pathname.split('/')[1] ?? '')

  return (
    <Layout style={{ minHeight: '100vh', background: colorBgLayout }}>
      <Layout.Sider
        width={232}
        style={{ background: colorBgContainer, borderRight: `1px solid ${colorBorderSecondary}` }}
      >
        <div style={{ padding: '20px 20px 4px' }}>
          <Typography.Title level={4} style={{ margin: 0 }}>
            CogniGraph
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Understand · Reason · Execute
          </Typography.Text>
        </div>
        <Menu
          style={{ background: colorBgContainer, borderInlineEnd: 'none', marginTop: 12 }}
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
              key: '/capabilities',
              icon: <ClusterOutlined />,
              label: <NavLink to="/capabilities">{t('menu.capability')}</NavLink>,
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
          ]}
        />
      </Layout.Sider>
      <Layout style={{ background: colorBgLayout }}>
        <Layout.Header
          style={{
            height: 52,
            lineHeight: '52px',
            padding: '0 24px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            background: colorBgContainer,
            borderBottom: `1px solid ${colorBorderSecondary}`,
            position: 'sticky',
            top: 0,
            zIndex: 10,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Tooltip
              title={healthy === true ? t('layout.healthy') : healthy === false ? t('layout.unhealthy') : t('layout.checking')}
            >
              <span
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  display: 'inline-block',
                  background: healthy === true ? colorSuccess : healthy === false ? colorError : colorTextSecondary,
                }}
              />
            </Tooltip>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {t('layout.backendStatus')}
            </Typography.Text>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Tooltip title={mode === 'dark' ? t('layout.toLight') : t('layout.toDark')}>
              <Button
                type="text"
                icon={mode === 'dark' ? <SunOutlined /> : <MoonOutlined />}
                onClick={toggleMode}
              />
            </Tooltip>
            <Button
              size="middle"
              type="text"
              icon={<GlobalOutlined />}
              onClick={() => setLocale(locale === 'zh' ? 'en' : 'zh')}
              title={locale === 'zh' ? 'Switch to English' : '切换到中文'}
            >
              {locale === 'zh' ? 'EN' : '中'}
            </Button>
          </div>
        </Layout.Header>
        <Layout.Content style={{ padding: 24, overflow: 'auto' }}>
          {healthy === false && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message={t('layout.downTitle')}
              description={t('layout.downDesc')}
            />
          )}
          <Outlet />
        </Layout.Content>
      </Layout>
    </Layout>
  )
}
