<script setup>
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'

const props = defineProps({
  open: {
    type: Boolean,
    default: false
  },
  selectedCount: {
    type: Number,
    default: 0
  },
  total: {
    type: Number,
    default: 0
  },
  filteredEvents: {
    type: Number,
    default: null
  },
  filteredChannelRows: {
    type: Number,
    default: null
  },
  filteredRawItems: {
    type: Number,
    default: null
  },
  hasActiveFilter: {
    type: Boolean,
    default: true
  },
  hasPendingFilterChanges: {
    type: Boolean,
    default: false
  },
  previewLoading: {
    type: Boolean,
    default: false
  },
  previewError: {
    type: String,
    default: ''
  },
  clearing: {
    type: Boolean,
    default: false
  }
})

const emit = defineEmits(['update:open', 'clear'])

const isOpen = computed({
  get: () => props.open,
  set: (val) => emit('update:open', val)
})

const effectiveEvents = computed(() =>
  props.filteredEvents !== null && props.filteredEvents !== undefined
    ? props.filteredEvents
    : props.total
)

const effectiveChannelRows = computed(() =>
  props.filteredChannelRows !== null && props.filteredChannelRows !== undefined
    ? props.filteredChannelRows
    : effectiveEvents.value
)

const hasCrossChannelExpansion = computed(
  () => effectiveChannelRows.value > effectiveEvents.value
)

const canClearFiltered = computed(
  () =>
    !props.clearing &&
    !props.previewLoading &&
    !props.previewError &&
    props.hasActiveFilter &&
    effectiveChannelRows.value > 0
)

const filteredButtonLabel = computed(() => {
  if (props.previewLoading) return '正在计算清除范围…'
  if (!props.hasActiveFilter) return '清除筛选（无有效条件）'
  if (hasCrossChannelExpansion.value) {
    return `清除筛选 ${effectiveEvents.value} 场（${effectiveChannelRows.value} 条渠道）`
  }
  return `清除筛选 ${effectiveEvents.value} 场`
})

function handleClear(scope) {
  emit('clear', scope)
}
</script>

<template>
  <Dialog v-model:open="isOpen">
    <DialogContent class="max-w-2xl p-7">
      <DialogHeader class="space-y-3">
        <DialogTitle class="flex items-center gap-2.5 text-xl font-bold text-destructive">
          <div class="w-9 h-9 rounded-full bg-red-100 dark:bg-red-950 flex items-center justify-center text-destructive shrink-0">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
              <polyline points="3 6 5 6 21 6" />
              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
            </svg>
          </div>
          <span>批量清除数据确认</span>
        </DialogTitle>
        <DialogDescription class="space-y-3 pt-2 text-sm leading-relaxed">
          <div v-if="previewLoading" class="text-slate-600 dark:text-slate-300">
            正在核对本次操作实际影响的演出场次与渠道记录数…
          </div>
          <div v-else-if="previewError" class="p-3 bg-amber-50 dark:bg-amber-950/40 rounded-lg border border-amber-200 dark:border-amber-900 text-amber-800 dark:text-amber-200 text-xs font-medium">
            无法计算筛选清除范围：{{ previewError }}。为避免误删，已禁用「清除筛选」，请重新打开或检查筛选条件。
          </div>
          <div v-else class="space-y-1.5">
            <div v-if="selectedCount > 0">
              您当前勾选了 <strong class="text-pink-600 font-bold text-base">{{ selectedCount }}</strong> 条记录。
            </div>
            <template v-if="hasActiveFilter">
              <div class="font-semibold text-slate-900 dark:text-slate-100">
                确定清除筛选结果？
              </div>
              <div>
                共 <strong class="text-blue-600 font-bold text-base">{{ effectiveEvents }}</strong> 场演出，涉及
                <strong class="text-destructive font-bold text-base">{{ effectiveChannelRows }}</strong> 条渠道记录<template v-if="filteredRawItems !== null && filteredRawItems !== undefined">（连带删除 <strong>{{ filteredRawItems }}</strong> 条原始记录）</template>。
              </div>
              <div v-if="hasCrossChannelExpansion" class="text-destructive font-medium">
                本次操作将同时删除对应渠道数据。
              </div>
            </template>
            <div v-else class="text-slate-600 dark:text-slate-300">
              当前未设置有效筛选条件；如需清空全库，请使用「清除全部」。
            </div>
          </div>

          <div
            v-if="hasPendingFilterChanges"
            class="p-3 bg-amber-50 dark:bg-amber-950/40 rounded-lg border border-amber-200 dark:border-amber-900 text-amber-800 dark:text-amber-200 text-xs font-medium"
          >
            筛选栏中存在尚未点击「筛选」生效的输入改动；本次「清除筛选」仅针对当前列表中已生效的筛选结果执行，不会扩大删除范围。
          </div>

          <div class="p-3 bg-red-50 dark:bg-red-950/40 rounded-lg border border-red-200 dark:border-red-900 text-destructive text-xs font-medium">
            ⚠️ 清除操作会直接连带删除对应的数据库原始记录，此操作不可撤销！清除后需重新在「数据采集」页获取数据。
          </div>
        </DialogDescription>
      </DialogHeader>

      <DialogFooter class="flex items-center justify-between sm:justify-between mt-6 pt-4 border-t">
        <Button variant="outline" size="default" class="px-5" @click="isOpen = false">取消</Button>
        <div class="flex items-center gap-3">
          <Button
            v-if="selectedCount > 0"
            variant="destructive"
            size="default"
            class="px-5 font-semibold"
            :disabled="clearing"
            @click="handleClear('selected')"
          >
            清除勾选 {{ selectedCount }} 条
          </Button>
          <Button
            variant="outline"
            size="default"
            class="border-destructive/40 text-destructive hover:bg-destructive/10 px-5 font-semibold"
            :disabled="!canClearFiltered"
            @click="handleClear('filtered')"
          >
            {{ filteredButtonLabel }}
          </Button>
          <Button
            variant="destructive"
            size="default"
            class="px-5 font-semibold"
            :disabled="clearing"
            @click="handleClear('all')"
          >
            清除全部
          </Button>
        </div>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
