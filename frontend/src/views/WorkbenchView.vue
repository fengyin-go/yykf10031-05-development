<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <!-- 跨模块联动面板：按模块显示关联业务信息 -->
    <div v-if="crossModuleInfo.show" class="cross-module-panel">
      <h4>{{ crossModuleInfo.title }}</h4>
      <ul class="cross-module-list">
        <li v-for="item in crossModuleInfo.items" :key="item.key" class="cross-module-item">
          <span class="cm-label">{{ item.label }}：</span>
          <span :class="{ 'cm-warn': item.warning }">{{ item.value }}</span>
        </li>
      </ul>
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 动作表单弹窗：调整方案、登记纪要、改期稿交接等需要随动作提交表单值 -->
    <div v-if="actionForm && actionFormMeta" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitActionForm">
        <h3>{{ actionFormMeta.title }}</h3>
        <p v-if="actionFormMeta.hint" class="modal-hint">{{ actionFormMeta.hint }}</p>
        <label v-for="field in actionFormMeta.fields" :key="field.key" class="create-field">
          <span>{{ field.label }}</span>
          <input
            v-model="actionValues[field.key]"
            :data-testid="`action-field-${field.key}`"
            :placeholder="field.placeholder || ''"
            :required="Boolean(field.required)"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="actionForm = null">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="acting">
            {{ acting ? '提交中…' : '确认办理' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="action-notice">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 需要随动作提交表单值的动作（按模块配置）
type ActionField = {
  key: string
  label: string
  placeholder?: string
  required?: boolean
  prefill?: string
}
type ActionFormMeta = { title: string; hint?: string; fields: ActionField[] }

const ACTION_FORMS: Record<string, Record<string, ActionFormMeta>> = {
  exhibition: {
    调整方案: {
      title: '调整展演方案',
      hint: '提交后方案回退为待审批，需重新审批；指定新稿经手人会使旧宣传稿的领用回执作废，留空则仍由原编辑续编。',
      fields: [
        { key: '举办日期', label: '举办日期', required: true, prefill: '举办日期', placeholder: '改期后的新日期' },
        { key: '举办场地', label: '举办场地', prefill: '举办场地' },
        { key: '媒体报道', label: '媒体报道', prefill: '媒体报道' },
        { key: '新稿经手人', label: '新稿经手人', placeholder: '获准接手宣传稿的编辑，可留空' },
        { key: '备注说明', label: '备注说明', prefill: '备注说明' },
      ],
    },
  },
  media_coverage: {
    登记纪要: {
      title: '登记采访纪要',
      hint: '纪要绑定稿件当前对应的方案日期，登记人领用稿件并获得领用回执。',
      fields: [
        { key: '采编编辑', label: '采编编辑', required: true, placeholder: '登记后成为本稿经手人' },
        { key: '纪要内容', label: '纪要内容', required: true, placeholder: '采访时间、对象与要点' },
      ],
    },
    改期稿交接: {
      title: '改期稿交接',
      hint: '展演重新获批后，把旧方案稿件的采访纪要移交到重新审批后的那版稿；旧稿回执已失效的，交接给获准接手的新稿经手人。',
      fields: [
        { key: '接手人', label: '接手人', placeholder: '留空则取展演方案指定的新稿经手人' },
      ],
    },
  },
}

const actionForm = ref<{ action: string; row: EntryRow } | null>(null)
const actionValues = ref<Record<string, string>>({})
const acting = ref(false)
const actionFormMeta = computed(() =>
  actionForm.value ? ACTION_FORMS[props.moduleKey]?.[actionForm.value.action] : undefined,
)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

// 跨模块联动数据
const crossInheritorRows = ref<EntryRow[]>([])
const crossMediaRows = ref<EntryRow[]>([])
const crossExhibitionRows = ref<EntryRow[]>([])

const crossModuleInfo = computed(() => {
  // 评估模块：显示关联传承人审批状态
  if (props.moduleKey === 'evaluation') {
    const inheritors = crossInheritorRows.value
    const items = inheritors.length > 0
      ? inheritors.map((r: EntryRow) => ({
          key: String(r.id),
          label: `${r['姓名'] || '—'}（${r['传承项目'] || '—'}）`,
          value: `${r.status || '—'} | ${r['传承状态'] || '—'}`,
          warning: String(r.status || '').includes('待审核') || String(r.status || '').includes('草稿'),
        }))
      : [{ key: 'none', label: '关联传承人', value: '暂无数据', warning: false }]
    return { show: true, title: '关联传承人审批状态', items }
  }

  // 展演模块：显示关联媒体报道统计
  if (props.moduleKey === 'exhibition') {
    const media = crossMediaRows.value
    const total = media.length
    const published = media.filter((r: EntryRow) => String(r.status) === '已收录').length
    const pending = media.filter((r: EntryRow) => String(r.status) === '待审核').length
    return {
      show: true,
      title: '关联媒体报道统计',
      items: [
        { key: 'total', label: '报道总数', value: String(total), warning: false },
        { key: 'published', label: '已收录', value: String(published), warning: false },
        { key: 'pending', label: '待审核', value: String(pending), warning: pending > 0 },
      ],
    }
  }

  // 宣传报道模块：收录前核对每份稿件关联展演的现行方案
  if (props.moduleKey === 'media_coverage') {
    const exhibitions = crossExhibitionRows.value
    const linked = rows.value.filter((r: EntryRow) => r['关联展演ID'] != null)
    const items = linked.length > 0
      ? linked.map((r: EntryRow) => {
          const exhibition = exhibitions.find((e: EntryRow) => Number(e.id) === Number(r['关联展演ID']))
          const receipt = r['领用回执']?.状态 ?? '未领用'
          const minutes = r['采访纪要']
          const minutesLabel = minutes
            ? `纪要${minutes.状态 ?? ''}（${minutes.登记编辑 ?? '—'}）`
            : '无纪要'
          const planLabel = exhibition
            ? `现行方案 ${exhibition['举办日期'] ?? '—'}（${exhibition.status ?? '—'}）`
            : '关联展演缺失'
          const stale =
            !exhibition ||
            exhibition.status !== '已批准' ||
            Boolean(r['方案日期'] && r['方案日期'] !== exhibition['举办日期'])
          return {
            key: String(r.id),
            label: `#${r.id} ${r['报道主题'] ?? '—'}（稿件方案日期 ${r['方案日期'] ?? '—'}）`,
            value: `${planLabel} ｜ 回执：${receipt} ｜ ${minutesLabel}`,
            warning: stale || receipt === '已失效',
          }
        })
      : [{ key: 'none', label: '关联展演稿件', value: '暂无关联展演的稿件', warning: false }]
    return { show: true, title: '展演方案核对（收录前请核对现行方案）', items }
  }

  return { show: false, title: '', items: [] }
})

// 加载跨模块联动数据
async function loadCrossRows() {
  crossInheritorRows.value = []
  crossMediaRows.value = []
  crossExhibitionRows.value = []
  if (props.moduleKey === 'evaluation') {
    try {
      const result = await listEntries('inheritor', {})
      crossInheritorRows.value = result.items
    } catch { /* 静默失败 */ }
  } else if (props.moduleKey === 'exhibition') {
    try {
      const result = await listEntries('media_coverage', {})
      crossMediaRows.value = result.items
    } catch { /* 静默失败 */ }
  } else if (props.moduleKey === 'media_coverage') {
    try {
      const result = await listEntries('exhibition', {})
      crossExhibitionRows.value = result.items
    } catch { /* 静默失败 */ }
  }
}

// 监听模块切换，加载跨模块数据
watch(
  () => props.moduleKey,
  () => {
    void loadCrossRows()
  },
  { immediate: true },
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  noticeMessage.value = ''
  const form = ACTION_FORMS[props.moduleKey]?.[action]
  if (form) {
    actionValues.value = Object.fromEntries(
      form.fields.map((field) => [field.key, field.prefill ? String(row[field.prefill] ?? '') : '']),
    )
    actionForm.value = { action, row }
    return
  }
  await submitAction(action, row, {})
}

async function submitActionForm() {
  if (!actionForm.value) return
  const { action, row } = actionForm.value
  acting.value = true
  try {
    const ok = await submitAction(action, row, actionValues.value)
    if (ok) actionForm.value = null
  } finally {
    acting.value = false
  }
}

async function submitAction(
  action: string,
  row: EntryRow,
  values: Record<string, string>,
): Promise<boolean> {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, values)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
    await loadCrossRows()
    return true
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
    return false
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
