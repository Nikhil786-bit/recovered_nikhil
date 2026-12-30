import React from 'react'
import { Routes, Route } from 'react-router-dom'
import Layout from './components/Layout.jsx'
import Dashboard from './pages/Dashboard.jsx'
import UploadDocuments from './pages/UploadDocuments.jsx'
import DocumentHistory from './pages/DocumentHistory.jsx'
import ExtractionResults from './pages/ExtractionResults.jsx'
import DynamicExtraction from './pages/DynamicExtraction.jsx'
import ExcelReports from './pages/ExcelReports.jsx'
import Settings from './pages/Settings.jsx'
import SystemLogs from './pages/SystemLogs.jsx'
import ProcessingStatus from './pages/ProcessingStatus.jsx'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/upload" element={<UploadDocuments />} />
        <Route path="/processing" element={<ProcessingStatus />} />
        <Route path="/history" element={<DocumentHistory />} />
        <Route path="/extraction" element={<ExtractionResults />} />
        <Route path="/dynamic-extraction" element={<DynamicExtraction />} />
        <Route path="/reports" element={<ExcelReports />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/logs" element={<SystemLogs />} />
        <Route path="*" element={<Dashboard />} />
      </Route>
    </Routes>
  )
}
