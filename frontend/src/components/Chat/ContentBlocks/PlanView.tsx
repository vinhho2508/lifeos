import React, { useState } from 'react'
import { Button, Disclosure } from '@heroui/react'
import { CheckCircle2, Circle, ListChecks, Loader2, CircleDot } from 'lucide-react'
import { PlanItem } from '@/types/chat'
import { Activity } from '../turn'
import ActivityList from './Activity'

interface PlanViewProps {
  items: PlanItem[]
  itemActivity: Map<string, Activity[]>
  otherActivity: Activity[]
  activeItemId: string | null
  isLive: boolean
}

const StatusIcon: React.FC<{ item: PlanItem; isActive: boolean }> = ({ item, isActive }) => {
  if (item.status === 'completed') return <CheckCircle2 className="size-4 text-success" aria-label="Done" />
  if (isActive) return <Loader2 className="size-4 animate-spin text-accent" aria-label="Working" />
  if (item.status === 'in_progress') return <CircleDot className="size-4 text-muted" aria-label="Started" />
  return <Circle className="size-4 text-muted" aria-label="Not started" />
}

/**
 * The turn's plan as the spine of the reply (specs/006 D3): each item shows its status,
 * and opens to the narration, reasoning and steps the agent did for it. The item being
 * worked on is open while the turn is live; finished ones collapse to one line.
 */
const PlanView: React.FC<PlanViewProps> = ({
  items,
  itemActivity,
  otherActivity,
  activeItemId,
  isLive,
}) => {
  // Items the user opened or closed by hand; the rest follow the live default.
  const [overrides, setOverrides] = useState<Record<string, boolean>>({})
  const done = items.filter((i) => i.status === 'completed').length

  const renderItem = (
    key: string,
    title: React.ReactNode,
    icon: React.ReactNode,
    activities: Activity[],
    defaultOpen: boolean,
    muted: boolean,
  ) => {
    const header = (
      <>
        <span className="flex size-4 shrink-0 items-center justify-center">{icon}</span>
        <span className={`min-w-0 flex-1 text-left text-sm ${muted ? 'text-muted' : 'text-foreground'}`}>
          {title}
        </span>
      </>
    )
    if (activities.length === 0) {
      return (
        <li key={key} className="flex items-start gap-2.5 px-3 py-2">
          {header}
        </li>
      )
    }
    const open = overrides[key] ?? defaultOpen
    return (
      <li key={key}>
        <Disclosure isExpanded={open} onExpandedChange={(v) => setOverrides((o) => ({ ...o, [key]: v }))}>
          <Disclosure.Heading>
            <Button
              slot="trigger"
              variant="ghost"
              fullWidth
              className="h-auto items-start justify-start gap-2.5 rounded-none px-3 py-2 font-normal"
            >
              {header}
              <span className="shrink-0 text-xs text-muted">{activities.length}</span>
              <Disclosure.Indicator className="mt-0.5 size-3.5 shrink-0 text-muted" />
            </Button>
          </Disclosure.Heading>
          <Disclosure.Content>
            <Disclosure.Body className="pb-2 pl-9 pr-3">
              <ActivityList activities={activities} isLive={isLive && key === activeItemId} />
            </Disclosure.Body>
          </Disclosure.Content>
        </Disclosure>
      </li>
    )
  }

  return (
    <div className="my-2 overflow-hidden rounded-xl border border-border bg-surface">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs text-muted">
        <ListChecks className="size-3.5" />
        <span className="font-medium text-foreground">Plan</span>
        <span>
          {done} of {items.length} done
        </span>
      </div>
      <ul className="divide-y divide-border">
        {items.map((item) =>
          renderItem(
            item.id,
            item.content,
            <StatusIcon item={item} isActive={isLive && item.id === activeItemId} />,
            itemActivity.get(item.id) ?? [],
            isLive && item.id === activeItemId,
            item.status === 'pending',
          ),
        )}
        {otherActivity.length > 0 &&
          renderItem(
            'other',
            'Other steps',
            <Circle className="size-4 text-muted" />,
            otherActivity,
            false,
            true,
          )}
      </ul>
    </div>
  )
}

export default PlanView
