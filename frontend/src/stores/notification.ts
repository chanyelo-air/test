import { defineStore } from 'pinia'
import { ref } from 'vue'
import { notificationApi, type NotificationItem } from '@/api'

export const useNotificationStore = defineStore('notification', () => {
  const unreadCount = ref(0)
  const recentNotifications = ref<NotificationItem[]>([])
  const dropdownVisible = ref(false)
  let pollTimer: ReturnType<typeof setInterval> | null = null

  async function fetchUnreadCount() {
    try {
      const { data } = await notificationApi.unreadCount()
      unreadCount.value = data.count
    } catch {
      // ignore
    }
  }

  async function fetchRecent() {
    try {
      const { data } = await notificationApi.list({ page: 1, page_size: 5, unread_only: false })
      recentNotifications.value = data.items
    } catch {
      // ignore
    }
  }

  async function markAsRead(id: number) {
    await notificationApi.markAsRead(id)
    const item = recentNotifications.value.find((n) => n.id === id)
    if (item) item.is_read = true
    if (unreadCount.value > 0) unreadCount.value--
  }

  async function markAllAsRead() {
    await notificationApi.markAllAsRead()
    recentNotifications.value.forEach((n) => (n.is_read = true))
    unreadCount.value = 0
  }

  function startPolling() {
    fetchUnreadCount()
    if (pollTimer) return
    pollTimer = setInterval(fetchUnreadCount, 30000)
    document.addEventListener('visibilitychange', onVisibilityChange)
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
    document.removeEventListener('visibilitychange', onVisibilityChange)
  }

  function onVisibilityChange() {
    if (document.visibilityState === 'visible') {
      fetchUnreadCount()
      if (dropdownVisible.value) fetchRecent()
    }
  }

  function openDropdown() {
    dropdownVisible.value = true
    fetchRecent()
  }

  function closeDropdown() {
    dropdownVisible.value = false
  }

  return {
    unreadCount,
    recentNotifications,
    dropdownVisible,
    fetchUnreadCount,
    fetchRecent,
    markAsRead,
    markAllAsRead,
    startPolling,
    stopPolling,
    openDropdown,
    closeDropdown,
  }
})
