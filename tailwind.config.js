/** @type {import('tailwindcss').Config} */

// VIZHI EDGE V2 tokens. The values live as CSS variables in src/tailwind.css
// (:root) so JavaScript — Chart.js colours in particular — reads the same
// numbers the stylesheet uses. Channels are space-separated RGB so Tailwind's
// opacity modifiers (bg-profit/10) keep working.
const token = (name) => `rgb(var(--ve-${name}) / <alpha-value>)`;

module.exports = {
  darkMode: 'class',
  content: [
    './dashboard/templates/**/*.html',
    './dashboard/static/**/*.js',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        display: ['"Space Grotesk"', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
      colors: {
        /* === V2 design tokens === */
        canvas: token('canvas'),                 // #050505 page background
        panel: {
          DEFAULT: token('panel'),               // #0E0E10 cards, sidebar, header
          2: token('panel-2'),                   // #141417 hover, table head, inputs
        },
        line: {
          DEFAULT: token('line'),                // #1A1A1A dividers, card edges
          strong: token('line-strong'),          // #262626 focus, active, inputs
        },
        fg: {
          DEFAULT: token('fg'),                  // #EDEDED primary text, accent
          muted: token('fg-muted'),              // #737373 labels
          faint: token('fg-faint'),              // #525252 disabled, placeholders
        },
        // Semantic colours are reserved for their states — never decoration.
        profit: token('profit'),                 // #10B981 positive PnL, LONG, READY
        loss: token('loss'),                     // #EF4444 negative PnL, errors, LIVE dot
        warn: token('warn'),                     // #F59E0B SAFE, platform paused, stale
        paper: token('paper'),                   // #3B82F6 PAPER tag and paper values only

        /* === LEGACY tokens — still used by pages not yet migrated to V2
               (mybot, reports, settings, admin, lab, billing, welcome, login).
               Remove each group once no template references it. === */
        brand: {
          bg: '#020617',
          surface: '#0F172A',
          card: '#111827',
          'card-border': '#1e293b',
          cyan: '#06B6D4',
          emerald: '#10B981',
          danger: '#EF4444',
          warning: '#F59E0B',
          accent: '#2563EB',
          textMuted: '#94a3b8',
        },
        surface: {
          dim: '#051424',
          low: '#08192b',
          card: '#0d1c2d',
          border: '#15293e',
          highlight: '#1a334d',
          variant: '#273647',
          container: '#122131',
          'container-low': '#0d1c2d',
          'container-high': '#1c2b3c',
          'container-lowest': '#010f1f',
          'container-highest': '#273647',
          bright: '#2c3a4c',
          elevated: '#1A2234',
        },
        primary: {
          DEFAULT: '#adc6ff',
          container: '#4d8eff',
          fixed: '#d8e2ff',
          'fixed-dim': '#adc6ff',
        },
        secondary: {
          DEFAULT: '#4cd7f6',
          container: '#03b5d3',
          fixed: '#acedff',
          'fixed-dim': '#4cd7f6',
        },
        tertiary: {
          DEFAULT: '#4edea3',
          container: '#00a572',
          fixed: '#6ffbbe',
          'fixed-dim': '#4edea3',
        },
        error: {
          DEFAULT: '#ffb4ab',
          container: '#93000a',
        },
        outline: {
          DEFAULT: '#8c909f',
          variant: '#424754',
        },
        'on-surface': '#d4e4fa',
        'on-surface-variant': '#c2c6d6',
        'on-primary': '#002e6a',
        'on-primary-container': '#00285d',
        'on-secondary': '#003640',
        'on-error': '#690005',
        'on-error-container': '#ffdad6',
        'surface-tint': '#adc6ff',
        'inverse-primary': '#005ac2',
        'inverse-surface': '#d4e4fa',
        'inverse-on-surface': '#233143',
        'trade-profit': '#10B981',
        'trade-loss': '#EF4444',
        'border-focus': 'rgba(59, 130, 246, 0.5)',
        'border-subtle': 'rgba(255, 255, 255, 0.08)',
        'brand-accent-glow': 'rgba(59, 130, 246, 0.25)',
      },
      borderRadius: {
        ctl: '4px',   // inputs, buttons, badges, table wrappers, tooltips
        card: '6px',  // cards, modals, sheets, banners
      },
      height: {
        hdr: '44px',     // desktop header
        mtop: '48px',    // mobile top bar
        tabbar: '56px',  // mobile bottom navigation (plus safe area)
      },
      spacing: {
        /* V2 */
        row: '32px',     // dense table row (desktop)
        touch: '44px',   // minimum touch target
        /* LEGACY */
        'screen-edge-padding': '1rem',
        'space-2xs': '0.25rem',
        'space-xs': '0.5rem',
        'space-sm': '0.75rem',
        'space-md': '1rem',
        'space-lg': '1.25rem',
        'space-xl': '1.5rem',
        'space-2xl': '2rem',
        'space-3xl': '2.5rem',
        'space-4xl': '3rem',
        'card-padding': '1.25rem',
        'touch-target-min': '2.75rem',
      },
      fontSize: {
        /* V2 type scale */
        'label': ['10.5px', { lineHeight: '14px', letterSpacing: '0.08em', fontWeight: '500' }],
        'ui-xs': ['11px', { lineHeight: '16px' }],
        'ui-sm': ['12px', { lineHeight: '16px' }],
        'ui': ['13px', { lineHeight: '20px' }],
        'kpi': ['18px', { lineHeight: '24px', fontWeight: '500' }],
        'hero': ['28px', { lineHeight: '32px', fontWeight: '600', letterSpacing: '-0.01em' }],
        'hero-lg': ['32px', { lineHeight: '36px', fontWeight: '600', letterSpacing: '-0.01em' }],
        'title': ['20px', { lineHeight: '28px', fontWeight: '600', letterSpacing: '-0.01em' }],
        /* LEGACY */
        'label-lg': ['14px', { lineHeight: '20px', letterSpacing: '0.01em', fontWeight: '500' }],
        'label-md': ['12px', { lineHeight: '16px', letterSpacing: '0.02em', fontWeight: '500' }],
        'body-lg': ['16px', { lineHeight: '24px', fontWeight: '400' }],
        'body-md': ['14px', { lineHeight: '20px', fontWeight: '400' }],
        'body-sm': ['12px', { lineHeight: '18px', fontWeight: '400' }],
        'headline-lg': ['28px', { lineHeight: '36px', letterSpacing: '-0.02em', fontWeight: '600' }],
        'headline-md': ['22px', { lineHeight: '30px', letterSpacing: '-0.015em', fontWeight: '600' }],
        'headline-sm': ['18px', { lineHeight: '26px', letterSpacing: '-0.01em', fontWeight: '600' }],
        'display-lg': ['40px', { lineHeight: '48px', letterSpacing: '-0.03em', fontWeight: '700' }],
        'display-lg-mobile': ['32px', { lineHeight: '40px', letterSpacing: '-0.02em', fontWeight: '700' }],
        'code-lg': ['16px', { lineHeight: '22px', letterSpacing: '-0.01em', fontWeight: '500' }],
        'code-md': ['13px', { lineHeight: '18px', letterSpacing: '0.00em', fontWeight: '500' }],
        'code-sm': ['11px', { lineHeight: '16px', letterSpacing: '0.02em', fontWeight: '400' }],
      },
    },
  },
  plugins: [],
}
