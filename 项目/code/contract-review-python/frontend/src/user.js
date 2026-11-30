import { reactive } from 'vue';

const TOKEN_KEY = 'auth_token';
const REFRESH_TOKEN_KEY = 'auth_refresh_token';
const USER_KEY = 'auth_user';

let currentUser = JSON.parse(localStorage.getItem(USER_KEY) || 'null');
export const authState = reactive({ user: currentUser });

export const getAuthToken = () => localStorage.getItem(TOKEN_KEY);
export const getRefreshToken = () => localStorage.getItem(REFRESH_TOKEN_KEY);

export const setAuthSession = ({ token, refreshToken, user }) => {
  localStorage.setItem(TOKEN_KEY, token);
  if (refreshToken) localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  currentUser = user;
  authState.user = user;
};

export const clearAuthSession = () => {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  localStorage.removeItem('user_id');
  currentUser = null;
  authState.user = null;
};

export const getCurrentUser = () => currentUser;

export const setCurrentUser = (user) => {
  currentUser = user;
  authState.user = user;
  localStorage.setItem(USER_KEY, JSON.stringify(user));
};

export const isAuthenticated = () => !!getAuthToken();

export const getUserId = () => currentUser?.id || null;

export const hasRole = (...roles) => roles.includes(currentUser?.role);
