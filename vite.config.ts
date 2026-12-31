import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { breadcrumbSchema, faqSchema, pageInfo, publicPaths, siteOrigin, structuredData, websiteSchema } from './src/seo'

const escape = (text: string) => text.replace(/[&<>"']/g, char => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[char]!)
function seoPlugin(origin: string): Plugin {
  let directory: string
  let isBuild: boolean
  function htmlFor(html: string, path: string) {
    const meta = pageInfo(path)
    const canonical = origin && meta.index ? `<link rel="canonical" href="${escape(new URL(path, origin).href)}" />` : ''
    // Mirror the schemas the React shell injects at runtime (shell.tsx
    // useHead) so raw HTML carries structured data without executing JS:
    // WebApplication (calculators), BreadcrumbList, FAQPage (calculators),
    // WebSite+SearchAction (home).
    const schemas = [
      structuredData(meta, origin, path),
      breadcrumbSchema(path, origin),
      faqSchema(path),
      path === '/' ? websiteSchema(origin) : undefined,
    ].filter(Boolean) as Record<string, unknown>[]
    const json = schemas.map(schema => `<script type="application/ld+json">${JSON.stringify(schema).replaceAll('<', '\\u003c')}</script>`).join('')
    // Static OG/Twitter tags: without these, non-JS scrapers (and crawlers
    // reading raw HTML) see no social metadata even though the React shell
    // sets them at runtime. og:image uses the existing SVG icon (no raster
    // OG asset exists for this site).
    const ogImage = origin ? escape(new URL('/calcspace.svg', origin).href) : '/calcspace.svg'
    const social = [
      `<meta property="og:title" content="${escape(meta.title)}" />`,
      `<meta property="og:description" content="${escape(meta.description)}" />`,
      `<meta property="og:type" content="website" />`,
      `<meta property="og:site_name" content="CalcSpace" />`,
      origin && meta.index ? `<meta property="og:url" content="${escape(new URL(path, origin).href)}" />` : '',
      `<meta property="og:image" content="${ogImage}" />`,
      `<meta name="twitter:card" content="summary" />`,
      `<meta name="twitter:title" content="${escape(meta.title)}" />`,
      `<meta name="twitter:description" content="${escape(meta.description)}" />`,
    ].join('')
    return html.replace(/<title>.*?<\/title>/g, `<title>${escape(meta.title)}</title>`)
      .replace(/<meta name="description"[^>]*>/g, `<meta name="description" content="${escape(meta.description)}" />`)
      .replace('</head>', `<meta name="robots" content="${origin && meta.index ? 'index,follow' : 'noindex,nofollow'}" />${canonical}${social}${json}\n  </head>`)
  }
  // /favorites and /history are intentionally NOT disallowed here: their
  // pages carry noindex in static HTML, and robots.txt Disallow would stop
  // Google from fetching them to process that directive (leaving any
  // previously-indexed URLs stuck as "blocked by robots.txt"). Deindexing
  // is the noindex meta's job, not robots.txt's.
  const robots = origin ? `User-agent: *\nAllow: /\nSitemap: ${origin}/sitemap.xml\n` : 'User-agent: *\nDisallow: /\n'
  const sitemap = (base: string) => `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${publicPaths.map(path => `  <url><loc>${escape(new URL(path,base).href)}</loc></url>`).join('\n')}\n</urlset>\n`

  return {
    name: 'calcspace-seo',
    configResolved(config) { directory = resolve(config.root, config.build.outDir); isBuild = config.command === 'build' },
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const path = request.url?.split('?')[0]
        if (path === '/robots.txt' || path === '/sitemap.xml') {
          response.setHeader('Content-Type', path === '/robots.txt' ? 'text/plain; charset=utf-8' : 'application/xml; charset=utf-8')
          response.end(path === '/robots.txt' ? robots : sitemap(origin || 'http://localhost:5173'))
        } else next()
      })
    },
    transformIndexHtml(html, context) {
      return context.server ? htmlFor(html, context.originalUrl?.split('?')[0].replace(/\/+$/, '') || '/') : html
    },
    async closeBundle() {
      if (!isBuild) return
      const template = await readFile(resolve(directory, 'index.html'), 'utf8')
      await Promise.all([...publicPaths, '/favorites', '/history', '/404'].map(async path => {
        const folder = path === '/404' ? directory : resolve(directory, '.' + path)
        await mkdir(folder, { recursive: true })
        return writeFile(resolve(folder, path === '/404' ? '404.html' : 'index.html'), htmlFor(template, path))
      }))
      await Promise.all([writeFile(resolve(directory,'robots.txt'), robots), writeFile(resolve(directory,'sitemap.xml'), sitemap(origin || 'http://localhost:5173'))])
    },
  }
}

export default defineConfig(({ mode }) => {
  const origin = siteOrigin(loadEnv(mode, process.cwd(), 'VITE_').VITE_SITE_URL)
  return { plugins: [react(), tailwind(), seoPlugin(origin)], server: { host: 'localhost', port: 5173, strictPort: true } }
})
