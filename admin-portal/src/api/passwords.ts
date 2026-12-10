import { api } from './client'
import type { OkResponse } from './types'

// Field names per backend/apps/accounts/serializers.py.
export const setupPassword = (setup_token: string, new_password: string, new_password_confirm: string) =>
  api.post<OkResponse>('/auth/password/setup', { setup_token, new_password, new_password_confirm })

export const requestReset = (id: string) => api.post<OkResponse>('/auth/password/reset/request', { id })

export const verifyReset = (id: string, otp: string) =>
  api.post<OkResponse & { reset_token: string }>('/auth/password/reset/verify', { id, otp })

export const completeReset = (reset_token: string, new_password: string, new_password_confirm: string) =>
  api.post<OkResponse>('/auth/password/reset/complete', { reset_token, new_password, new_password_confirm })

export const changePassword = (current: string, next: string) =>
  api.post<OkResponse>('/auth/password/change', { current, next })
