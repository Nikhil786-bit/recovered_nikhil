import React, { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import Icon from './Icon.jsx'
import { apiGet } from '../api.js'

const MAIN_NAV = [
  { to: '/', label: 'Dashboard', icon: 'dashboard', end: true },
  { to: '/upload', label: 'Upload Documents', icon: 'upload' },
  { to: '/history', label: 'Document History', icon: 'history' },
  { to: '/extraction', label: 'Extraction Results', icon: 'extraction' },
  { to: '/comparison', label: 'Document Comparison', icon: 'comparison' },
  { to: '/discrepancies', label: 'Discrepancy Report', icon: 'discrepancy' },
  { to: '/reports', label: 'Excel Reports', icon: 'reports' },
]

const SYSTEM_NAV = [
  { to: '/settings', label: 'Settings', icon: 'settings' },
  { to: '/logs', label: 'System Logs', icon: 'logs' },
]

const TITLES = {
  '/': 'Dashboard',
  '/upload': 'Upload Documents',
  '/history': 'Document History',
  '/extraction': 'Extraction Results',
  '/comparison': 'Document Comparison',
  '/discrepancies': 'Discrepancy Report',
  '/reports': 'Excel Reports',
  '/settings': 'Settings',
  '/logs': 'System Logs',
}

function LogoMark({ size = 34 }) {
  return (
    <span className="logo-mark" style={{ width: size, height: size }}>
      <svg viewBox="0 0 32 32" width={size - 12} height={size - 12} aria-hidden="true">
        <path d="M16 3l11 6.5v13L16 29 5 22.5v-13z" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round" />
        <path d="M16 9.5l5.5 3.2v6.6L16 22.5l-5.5-3.2v-6.6z" fill="currentColor" />
      </svg>
    </span>
  )
}

export default function Layout() {
  const [settings, setSettings] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const location = useLocation()

  useEffect(() => {
    apiGet('/settings').then(setSettings).catch(() => {})
  }, [])

  useEffect(() => {
    setSidebarOpen(false)
    setProfileOpen(false)
  }, [location.pathname])

  const profile = settings?.profile || {
    name: 'Demo User', role: 'Document Controller', initials: 'DU',
  }
  const company = 'Toyota Tsusho'
  const appName = 'AI-Based Document Verification'
  const customer = settings?.settings?.customer_label || appName
  const title = TITLES[location.pathname] || 'Dashboard'

  const renderNav = (items) =>
    items.map((item) => (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.end}
        className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}
      >
        <Icon name={item.icon} size={18} />
        <span>{item.label}</span>
      </NavLink>
    ))

  return (
    <div className="app-shell">
      {sidebarOpen && <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />}

      <aside className={`sidebar${sidebarOpen ? ' open' : ''}`}>
        <div className="sidebar-brand">
          <LogoMark />
          <div>
            <div className="brand-name">{company}</div>
            <div className="brand-sub">AI-BASED DOCUMENT VERIFICATION</div>
          </div>
        </div>

        <nav className="sidebar-nav">
          <div className="nav-section-label">MAIN</div>
          {renderNav(MAIN_NAV)}
          <div className="nav-section-label">SYSTEM</div>
          {renderNav(SYSTEM_NAV)}
        </nav>

        <div className="sidebar-footer">
          <div className="user-card">
            <div className="avatar">{profile.initials}</div>
            <div className="user-meta">
              <div className="user-name">{profile.name}</div>
              <div className="user-role">{profile.role}</div>
            </div>
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button className="icon-btn menu-btn" onClick={() => setSidebarOpen(true)} aria-label="Open menu">
              <Icon name="menu" size={20} />
            </button>
            <LogoMark size={30} />
            <div className="topbar-titles">
              <div className="topbar-customer">{company}</div>
              <div className="topbar-page">{customer} · {title}</div>
            </div>
          </div>

          <div className="topbar-right">
            <button className="icon-btn notif-btn" aria-label="Notifications">
              <Icon name="bell" size={19} />
              <span className="notif-dot" />
            </button>

            <div className="profile-menu">
              <button className="profile-trigger" onClick={() => setProfileOpen((v) => !v)}>
                <span className="avatar avatar-sm">{profile.initials}</span>
                <span className="profile-trigger-text">
                  <strong>{profile.name}</strong>
                  <small>{profile.role}</small>
                </span>
                <Icon name="chevron" size={15} />
              </button>

              {profileOpen && (
                <div className="profile-dropdown">
                  <div className="dropdown-head">
                    <span className="avatar">{profile.initials}</span>
                    <div>
                      <div className="user-name">{profile.name}</div>
                      <div className="user-role">{profile.role}</div>
                    </div>
                  </div>
                  <div className="dropdown-divider" />
                  <Link to="/settings" className="dropdown-item">
                    <Icon name="settings" size={16} /> Settings
                  </Link>
                  <Link to="/logs" className="dropdown-item">
                    <Icon name="logs" size={16} /> System Logs
                  </Link>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
