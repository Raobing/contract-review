import { createRouter, createWebHistory } from 'vue-router'

const Home = () => import('../views/Home.vue')
const Review = () => import('../views/Review.vue')
const QnA = () => import('../views/QnA.vue')
const Settings = () => import('../views/Settings.vue')
const Approvals = () => import('../views/Approvals.vue')
const Risks = () => import('../views/Risks.vue')
const Business = () => import('../views/Business.vue')
const RiskControl = () => import('../views/RiskControl.vue')
const Login = () => import('../views/Login.vue')
const Ledger = () => import('../views/Ledger.vue')
import { getCurrentUser, isAuthenticated } from '../user'

const routes = [
  {
    path: '/login',
    name: 'Login',
    component: Login,
    meta: { public: true }
  },
  {
    path: '/',
    name: 'Home',
    component: Home
  },
  {
    path: '/review',
    name: 'Review',
    component: Review
  },
  {
    path: '/history',
    redirect: '/'
  },
  {
    path: '/qna',
    name: 'QnA',
    component: QnA
  },
  {
    path: '/settings',
    name: 'Settings',
    component: Settings,
    meta: { roles: ['admin', 'legal_manager'] }
  },
  {
    path: '/approvals',
    name: 'Approvals',
    component: Approvals,
    meta: { roles: ['admin', 'legal_manager', 'reviewer'] }
  },
  {
    path: '/risks',
    name: 'Risks',
    component: Risks
  },
  {
    path: '/business',
    name: 'Business',
    component: Business
  },
  {
    path: '/risk-control',
    name: 'RiskControl',
    component: RiskControl,
    meta: { roles: ['admin', 'legal_manager', 'risk_manager', 'reviewer'] }
  },
  {
    path: '/ledger',
    name: 'Ledger',
    component: Ledger
  }
]

const router = createRouter({
  history: createWebHistory(process.env.BASE_URL),
  routes
})

router.beforeEach((to) => {
  if (!to.meta.public && !isAuthenticated()) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.path === '/login' && isAuthenticated()) {
    return '/'
  }
  if (to.meta.roles?.length) {
    const role = getCurrentUser()?.role;
    if (!to.meta.roles.includes(role)) return '/';
  }
  return true
})

export default router 
