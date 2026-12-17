<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { useSystemStatusStore } from '@/stores/systemStatus'
import NavIcon from '@/components/NavIcon.vue'

const route = useRoute()
const systemStatus = useSystemStatusStore()

const isCollapsed = ref(false)
const isMobileMenuOpen = ref(false)

const menuTriggerRef = ref(null)
const closeDrawerBtnRef = ref(null)

const navGroups = [
  {
    label: 'Pemantauan',
    items: [
      { to: '/', label: 'Beranda', icon: 'home' },
      { to: '/cctv', label: 'Pemantauan CCTV', icon: 'cctv' },
    ],
  },
  {
    label: 'Analisis & Riset',
    items: [
      { to: '/analisis', label: 'Hasil Analisis', icon: 'analysis' },
      { to: '/tentang', label: 'Tentang Sistem', icon: 'about' },
    ],
  },
]

function toggleCollapse() {
  isCollapsed.value = !isCollapsed.value
}

async function openMobileMenu() {
  isMobileMenuOpen.value = true
  await nextTick()
  closeDrawerBtnRef.value?.focus()
}

async function closeMobileMenu({ restoreFocus = true } = {}) {
  if (!isMobileMenuOpen.value) return
  isMobileMenuOpen.value = false
  if (restoreFocus) {
    await nextTick()
    menuTriggerRef.value?.focus()
  }
}

function handleKeydown(event) {
  if (event.key === 'Escape' && isMobileMenuOpen.value) {
    closeMobileMenu({ restoreFocus: true })
  }
}

function handleResize() {
  if (window.innerWidth > 960 && isMobileMenuOpen.value) {
    isMobileMenuOpen.value = false
  }
}

watch(
  () => route.fullPath,
  () => {
    closeMobileMenu({ restoreFocus: false })
  },
)

onMounted(() => {
  systemStatus.startPolling()
  window.addEventListener('keydown', handleKeydown)
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  systemStatus.stopPolling()
  window.removeEventListener('keydown', handleKeydown)
  window.removeEventListener('resize', handleResize)
})
</script>

<template>
  <a class="skip-link" href="#main-content">Lewati ke konten utama</a>

  <div class="app-shell" :class="{ 'app-shell--collapsed': isCollapsed }">
    <div
      v-if="isMobileMenuOpen"
      class="drawer-backdrop"
      aria-hidden="true"
      @click="closeMobileMenu({ restoreFocus: true })"
    ></div>

    <aside
      id="side-navigation"
      class="sidebar"
      :class="{
        'sidebar--collapsed': isCollapsed,
        'sidebar--open': isMobileMenuOpen,
      }"
      aria-label="Navigasi samping dashboard"
    >
      <div class="sidebar__brand">
        <RouterLink to="/" class="brand-link" aria-label="Beranda Monitor Cabai RT-DETR">
          <span class="brand-mark">
            <NavIcon name="brand" :size="24" />
          </span>
          <span v-show="!isCollapsed || isMobileMenuOpen" class="brand-text">
            <strong class="brand-text__name">Monitor Cabai</strong>
            <span class="brand-text__sub">RT-DETR Vision</span>
          </span>
        </RouterLink>

        <button
          type="button"
          class="icon-btn sidebar__collapse-btn"
          :aria-expanded="!isCollapsed"
          :aria-label="isCollapsed ? 'Perluas side navbar' : 'Perkecil side navbar'"
          :title="isCollapsed ? 'Perluas side navbar' : 'Perkecil side navbar'"
          @click="toggleCollapse"
        >
          <NavIcon :name="isCollapsed ? 'expand' : 'collapse'" :size="18" />
        </button>

        <button
          ref="closeDrawerBtnRef"
          type="button"
          class="icon-btn sidebar__close-btn"
          aria-label="Tutup menu navigasi"
          @click="closeMobileMenu({ restoreFocus: true })"
        >
          <NavIcon name="close" :size="20" />
        </button>
      </div>

      <nav class="sidebar__nav" aria-label="Navigasi utama">
        <div v-for="group in navGroups" :key="group.label" class="nav-group">
          <p v-show="!isCollapsed || isMobileMenuOpen" class="nav-group__label">
            {{ group.label }}
          </p>
          <ul class="nav-list">
            <li v-for="item in group.items" :key="item.to">
              <RouterLink
                :to="item.to"
                class="nav-link"
                :aria-label="item.label"
                :title="isCollapsed && !isMobileMenuOpen ? item.label : undefined"
              >
                <span class="nav-link__icon">
                  <NavIcon :name="item.icon" :size="20" />
                </span>
                <span v-show="!isCollapsed || isMobileMenuOpen" class="nav-link__label">
                  {{ item.label }}
                </span>
              </RouterLink>
            </li>
          </ul>
        </div>
      </nav>

      <div class="sidebar__footer">
        <div
          class="sidebar-status"
          :class="{
            'sidebar-status--ok': systemStatus.status === 'connected',
            'sidebar-status--error': systemStatus.status === 'error',
            'sidebar-status--neutral': systemStatus.status === 'loading',
          }"
          :title="systemStatus.statusLabel"
        >
          <span class="sidebar-status__dot" aria-hidden="true"></span>
          <span v-show="!isCollapsed || isMobileMenuOpen" class="sidebar-status__text">
            {{ systemStatus.statusLabel }}
          </span>
          <span v-if="isCollapsed && !isMobileMenuOpen" class="sr-only">
            {{ systemStatus.statusLabel }}
          </span>
        </div>
      </div>
    </aside>

    <div class="workspace">
      <header class="topbar">
        <button
          ref="menuTriggerRef"
          type="button"
          class="btn btn--secondary mobile-menu-btn"
          :aria-expanded="isMobileMenuOpen"
          aria-controls="side-navigation"
          @click="openMobileMenu"
        >
          <NavIcon name="menu" :size="18" />
          <span>Menu</span>
        </button>

        <p class="topbar__title">
          Pengembangan Sistem Visi Komputer Cerdas Berbasis RT-DETR untuk Analisis Spasio-Temporal
          dan Estimasi Laju Perubahan Kematangan Cabai Rawit
        </p>

        <div class="topbar__right">
          <span
            class="status-tag"
            :class="{
              'status-tag--ok': systemStatus.status === 'connected',
              'status-tag--error': systemStatus.status === 'error',
              'status-tag--neutral': systemStatus.status === 'loading',
            }"
          >
            <span class="status-tag__dot" aria-hidden="true"></span>
            <span>{{ systemStatus.statusLabel }}</span>
          </span>
        </div>
      </header>

      <main id="main-content" class="main-content" tabindex="-1">
        <RouterView />
      </main>

      <footer class="app-footer">
        <p class="app-footer__text">
          Sistem Pemantauan Kematangan Cabai Berbasis RT-DETR · Jadwal Capture WITA (08:00, 13:00,
          17:00)
        </p>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100dvh;
  display: grid;
  grid-template-columns: var(--sidebar-width) minmax(0, 1fr);
  transition: grid-template-columns 0.18s ease;
}

.app-shell--collapsed {
  grid-template-columns: var(--sidebar-collapsed) minmax(0, 1fr);
}

.sidebar {
  position: sticky;
  top: 0;
  height: 100dvh;
  display: flex;
  flex-direction: column;
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-subtle);
  padding: 16px 12px;
  z-index: 30;
}

.sidebar__brand {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border-subtle);
}

.brand-link {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  min-height: 44px;
  text-decoration: none;
  color: var(--text-primary);
  border-radius: var(--radius-sm);
  padding: 4px;
}

.brand-link:hover {
  background: var(--bg-subtle);
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: var(--radius-sm);
  background: var(--color-core-tint);
  color: var(--color-core);
  flex-shrink: 0;
}

.brand-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.brand-text__name {
  font-size: 0.9375rem;
  line-height: 1.2;
  color: var(--text-primary);
}

.brand-text__sub {
  font-size: 0.75rem;
  color: var(--text-secondary);
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  min-height: 44px;
  padding: 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  flex-shrink: 0;
}

.icon-btn:hover {
  background: var(--bg-subtle);
}

.sidebar--collapsed .sidebar__brand {
  flex-direction: column;
  align-items: center;
}

.sidebar__close-btn {
  display: none;
}

.sidebar__nav {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 16px 0;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.nav-group__label {
  margin: 0 0 8px;
  padding: 0 10px;
  font-size: 0.75rem;
  font-weight: 700;
  color: var(--text-secondary);
}

.nav-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.nav-link {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 44px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  border-left: 3px solid transparent;
  color: var(--text-secondary);
  font-weight: 500;
  text-decoration: none;
  transition:
    background-color 0.14s ease,
    color 0.14s ease,
    border-color 0.14s ease;
}

.nav-link:hover {
  background: var(--bg-subtle);
  color: var(--text-primary);
}

.nav-link:active {
  background: #e3dfd4;
}

.nav-link.router-link-exact-active {
  background: var(--color-core-tint);
  border-left-color: var(--color-core);
  color: var(--color-core);
  font-weight: 700;
}

.nav-link__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.nav-link__label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar--collapsed .nav-link {
  justify-content: center;
  padding: 10px 0;
}

.sidebar__footer {
  padding-top: 12px;
  border-top: 1px solid var(--border-subtle);
}

.sidebar-status {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 40px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  font-size: 0.8125rem;
  font-weight: 600;
  border: 1px solid transparent;
}

.sidebar--collapsed .sidebar-status {
  justify-content: center;
  padding: 8px 0;
}

.sidebar-status__dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex-shrink: 0;
}

.sidebar-status--ok {
  background: var(--color-core-tint);
  color: var(--color-core);
  border-color: #b7d7bf;
}

.sidebar-status--ok .sidebar-status__dot {
  background: var(--color-core);
}

.sidebar-status--error {
  background: var(--color-accent-tint);
  color: var(--color-accent-text);
  border-color: #e5b3b6;
}

.sidebar-status--error .sidebar-status__dot {
  background: var(--color-accent-text);
}

.sidebar-status--neutral {
  background: var(--bg-subtle);
  color: var(--text-secondary);
  border-color: var(--border-subtle);
}

.sidebar-status--neutral .sidebar-status__dot {
  background: var(--text-secondary);
}

.workspace {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  min-height: var(--topbar-min-height);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 20px;
  padding: 14px 28px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
}

.topbar__title {
  margin: 0;
  flex: 1 1 360px;
  min-width: 0;
  font-size: 0.9375rem;
  font-weight: 700;
  line-height: 1.35;
  color: var(--text-primary);
}

.topbar__right {
  flex-shrink: 0;
}

.mobile-menu-btn {
  display: none;
  flex-shrink: 0;
}

.main-content {
  flex: 1 1 auto;
  width: 100%;
  max-width: 1280px;
  margin: 0 auto;
  padding: 24px 28px 36px;
}

.app-footer {
  padding: 14px 28px;
  border-top: 1px solid var(--border-subtle);
  background: var(--bg-sidebar);
}

.app-footer__text {
  margin: 0;
  font-size: 0.8125rem;
  color: var(--text-secondary);
}

.drawer-backdrop {
  display: none;
}

@media (max-width: 1120px) {
  .topbar {
    padding: 14px 20px;
  }

  .main-content {
    padding: 20px 20px 32px;
  }

  .app-footer {
    padding: 14px 20px;
  }
}

@media (max-width: 960px) {
  .app-shell,
  .app-shell--collapsed {
    grid-template-columns: 1fr;
  }

  .drawer-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    background: rgba(27, 33, 27, 0.45);
    z-index: 40;
  }

  .sidebar {
    position: fixed;
    top: 0;
    left: 0;
    bottom: 0;
    width: min(300px, 86vw);
    padding-bottom: max(16px, env(safe-area-inset-bottom));
    transform: translateX(-100%);
    transition: transform 0.2s ease;
    box-shadow: var(--shadow-drawer);
    z-index: 50;
  }

  .sidebar.sidebar--open {
    transform: translateX(0);
  }

  .sidebar--collapsed .sidebar__brand {
    flex-direction: row;
  }

  .sidebar--collapsed .nav-link {
    justify-content: flex-start;
    padding: 10px 12px;
  }

  .sidebar--collapsed .sidebar-status {
    justify-content: flex-start;
    padding: 8px 10px;
  }

  .sidebar__collapse-btn {
    display: none;
  }

  .sidebar__close-btn {
    display: inline-flex;
  }

  .topbar {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    gap: 10px 12px;
    padding: 12px 16px;
  }

  .mobile-menu-btn {
    display: inline-flex;
    grid-column: 1;
    grid-row: 1;
  }

  .topbar__right {
    grid-column: 2;
    grid-row: 1;
    justify-self: end;
    max-width: 100%;
  }

  .topbar__title {
    grid-column: 1 / -1;
    grid-row: 2;
    font-size: 0.875rem;
    padding-top: 8px;
    border-top: 1px solid var(--border-subtle);
  }

  .main-content {
    padding: 16px 14px 28px;
  }

  .app-footer {
    padding: 12px 14px;
  }
}
</style>
