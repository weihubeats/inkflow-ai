import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: () => import('./views/Home.vue') },
    { path: '/tasks', name: 'dashboard', component: () => import('./views/Dashboard.vue') },
    { path: '/jobs/:id', name: 'job-detail', component: () => import('./views/JobDetail.vue') },
    { path: '/articles', name: 'articles', component: () => import('./views/Articles.vue') },
    { path: '/ai-media', name: 'ai-media', component: () => import('./views/AiMedia.vue') },
    { path: '/images', name: 'images', component: () => import('./views/Images.vue') },
    { path: '/trending', name: 'trending', component: () => import('./views/Trending.vue') },
    { path: '/style', name: 'style', component: () => import('./views/Style.vue') },
    { path: '/settings', name: 'settings', component: () => import('./views/SettingsView.vue') },
  ],
})

export default router
