import { MessageSquare, LayoutGrid, BookOpen, CalendarClock, Settings } from 'lucide-react'

export const navItems = [
  { path: '/chat', label: 'Chat', icon: MessageSquare },
  { path: '/tasks', label: 'Tasks', icon: LayoutGrid },
  { path: '/knowledge-base', label: 'Knowledge', icon: BookOpen },
  { path: '/scheduled-jobs', label: 'Jobs', icon: CalendarClock },
  { path: '/settings', label: 'Settings', icon: Settings },
]
