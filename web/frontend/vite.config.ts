import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  // Tailwind v4 走官方 Vite 插件（CSS-first，无需 tailwind.config.js）：
  // src/index.css 顶部的 @import 'tailwindcss' 由它接管，
  // src/styles/base.css 里的 @theme 会被编译成 --color-* 原子类。
  plugins: [react(), tailwindcss()],
  base: './',  // 相对路径，适配 proxy
})
