import { createRouter, createWebHistory } from 'vue-router'
import HomeView from '../views/HomeView.vue'
import CctvView from '../views/CctvView.vue'
import AnalysisView from '../views/AnalysisView.vue'
import AboutView from '../views/AboutView.vue'

const BASE_TITLE =
  'Pengembangan Sistem Visi Komputer Cerdas Berbasis RT-DETR untuk Analisis Spasio-Temporal dan Estimasi Laju Perubahan Kematangan Cabai'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      name: 'home',
      component: HomeView,
      meta: {
        title: `Beranda | ${BASE_TITLE}`,
      },
    },
    {
      path: '/cctv',
      name: 'cctv',
      component: CctvView,
      meta: {
        title: `Pemantauan CCTV | ${BASE_TITLE}`,
      },
    },
    {
      path: '/analisis',
      name: 'analysis',
      component: AnalysisView,
      meta: {
        title: `Hasil Analisis | ${BASE_TITLE}`,
      },
    },
    {
      path: '/tentang',
      name: 'about',
      component: AboutView,
      meta: {
        title: `Tentang Sistem | ${BASE_TITLE}`,
      },
    },
  ],
})

router.afterEach((to) => {
  if (typeof to.meta?.title === 'string') {
    document.title = to.meta.title
  }
})

export default router
