import { api } from './client'
import type { AccountResponse, OkResponse } from './types'

export const fetchMe = () => api.get<AccountResponse>('/auth/me')
// Field names per backend LoginSerializer: `id` and `password`.
export const login = (id: string, password: string) =>
  api.post<AccountResponse>('/auth/login', { id, password })
export const logout = () => api.post<OkResponse>('/auth/logout')
