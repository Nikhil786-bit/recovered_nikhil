import React, { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import Icon from './Icon.jsx'
import { apiGet } from '../api.js'
import argusLogo from '../assets/ArgusBlackLogo.png'

const MAIN_NAV = [
  { to: '/', label: 'Dashboard', icon: 'dashboard', end: true },
  { to: '/upload', label: 'Upload Documents', icon: 'upload' },
  { to: '/processing', label: 'Document Processing', icon: 'history' },
  { to: '/history', label: 'Document History', icon: 'history' },
  { to: '/extraction', label: 'Extraction Results', icon: 'extraction' },
  { to: '/dynamic-extraction', label: 'Dynamic Extraction', icon: 'extraction' },
  { to: '/reports', label: 'Excel Reports', icon: 'reports' },
]

const SYSTEM_NAV = [
  { to: '/settings', label: 'Settings', icon: 'settings' },
  { to: '/logs', label: 'System Logs', icon: 'logs' },
]

const TITLES = {
  '/': 'Dashboard',
  '/upload': 'Upload Documents',
  '/processing': 'Document Processing',
  '/history': 'Document History',
  '/extraction': 'Extraction Results',
  '/dynamic-extraction': 'Dynamic Extraction',
  '/reports': 'Excel Reports',
  '/settings': 'Settings',
  '/logs': 'System Logs',
}

function LogoMark({ size = 26 }) {
  return (
    <span className="logo-mark">
      <img className="logo-img" src={argusLogo} alt="ARGUS" style={{ height: size }} />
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
          <LogoMark size={36} />
          <div className="brand-sub">AI-BASED DOCUMENT VERIFICATION</div>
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
              <div className="topbar-page">{customer} · {title}</div>
            </div>
          </div>

          <div className="topbar-right">
            <button className="icon-btn" aria-label="Refresh" title="Refresh page" onClick={() => window.location.reload()}>
              <Icon name="refresh" size={19} />
            </button>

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
