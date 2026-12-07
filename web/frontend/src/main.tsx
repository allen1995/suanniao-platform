import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import ErrorBoundary from './components/ErrorBoundary.tsx'

export const BUILD_ID = 'subnav-1';
// 打到控制台，便于确认浏览器加载的是最新前端（排查缓存旧包）
console.log(`%c蒜鸟 build: ${BUILD_ID}`, 'color:#8b5cf6;font-weight:bold');

const root = createRoot(document.getElementById('root')!)

// 开发期组件总览页 /__kit。`import.meta.env.DEV` 在 build 时被替换为 false，
// 这段整体是死代码，KitPage 模块与它 import 的 kit.css 都不会进生产包。
// 用动态 import 而不是顶层静态 import：静态 import 的 JS 会被 tree-shake，
// 但 Vite 仍会把它的 CSS 副作用抽进主样式表（实测多 3 条 .kit-* 规则）。
// pathname 先去掉末尾斜杠：/__kit 与 /__kit/ 都要能进（部分客户端/代理会补斜杠）。
const path = location.pathname.replace(/\/+$/, '')
if (import.meta.env.DEV && path === '/__kit') {
  void import('./ui/KitPage').then(({ KitPage }) => {
    root.render(<KitPage />)
  })
} else {
  root.render(
    <StrictMode>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </StrictMode>,
  )
}
