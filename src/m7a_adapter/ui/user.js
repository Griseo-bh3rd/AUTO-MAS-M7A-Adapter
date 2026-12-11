globalThis.__AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui, blocks, controls } = globalThis.__AUTO_MAS_HOST__
  const { computed, defineComponent, h, reactive, ref, watch } = vue
  const { BasicInfoBlock, NotifyBlock } = blocks

  return defineComponent({
    name: 'M7AUserPanel',
    props: {
      panel: { type: Object, required: true },
    },
    setup(props) {
      const panel = props.panel

      const text = key => {
        const value = panel.t(key)
        return value === key ? undefined : value
      }
      const label = (group, field) => ({
        text: text(`${group}.${field}.label`) ?? field,
        hint: text(`${group}.${field}.tip`),
      })

      const disabled = computed(() => panel.locked.value || panel.busy.value)
      const info = computed(() => panel.values.value?.Info ?? {})

      const installPath = computed(() => String(info.value.InstallPath ?? '').trim())
      const targetKind = computed(() =>
        info.value.TargetKind === 'Workflow' ? 'Workflow' : 'Task'
      )

      const draft = reactive({ Task: '', Workflow: '', Account: '' })
      watch(
        () => [panel.configRevision.value, info.value],
        () => {
          draft.Task = String(info.value.Task ?? '')
          draft.Workflow = String(info.value.Workflow ?? '')
          draft.Account = String(info.value.Account ?? '')
        },
        { immediate: true, deep: true }
      )

      async function save(group, field, value) {
        const result = await panel.saveConfig([{ group, field, value }], 'commit')
        if (!result.ok) {
          panel.notify('error', result.message || text('panel.saveFailed') || 'Save failed')
        }
      }

      // 动态下拉：与声明式表单使用同一组插件只读端点，安装目录为空时返回空列表。
      const options = reactive({ tasks: [], workflows: [], accounts: [] })
      const optionError = ref('')
      async function loadOptions() {
        const root = installPath.value
        if (!root) {
          options.tasks = []
          options.workflows = []
          options.accounts = []
          return
        }
        const query = `?path=${encodeURIComponent(root)}`
        const fetchList = async path => {
          try {
            const result = await panel.request('GET', `${path}${query}`)
            const list = result?.data?.data
            return Array.isArray(list) ? list : []
          } catch {
            optionError.value = text('panel.actionFailed') || ''
            return []
          }
        }
        const [tasks, workflows, accounts] = await Promise.all([
          fetchList('/options/tasks'),
          fetchList('/options/workflows'),
          fetchList('/options/accounts'),
        ])
        options.tasks = tasks
        options.workflows = workflows
        options.accounts = accounts
      }
      watch(installPath, () => void loadOptions(), { immediate: true })

      const busyAction = ref('')
      async function run(group, field) {
        if (busyAction.value) return
        busyAction.value = `${group}.${field}`
        try {
          const outcome = await panel.runAction(group, field)
          if (outcome === 'error') {
            panel.notify('error', text('panel.actionFailed') || 'Action failed')
          }
        } catch {
          panel.notify('error', text('panel.actionFailed') || 'Action failed')
        } finally {
          busyAction.value = ''
        }
      }

      const fieldFrame = (meta, control) =>
        h(
          antd.FormItem,
          { class: 'm7a-field' },
          {
            label: () =>
              h(ui.FieldLabelWithHint, {
                text: meta.text,
                hint: meta.hint,
                variant: 'form',
              }),
            default: () => control,
          }
        )

      const selectField = (group, field, value, choices, onChange) =>
        fieldFrame(
          label(group, field),
          h(antd.Select, {
            value,
            size: 'large',
            class: 'm7a-select',
            disabled: disabled.value || !installPath.value,
            listHeight: controls.DEFAULT_DROPDOWN_LIST_HEIGHT,
            getPopupContainer: controls.resolvePluginPopupContainer,
            options: choices.map(choice => ({ value: choice.value, label: choice.label })),
            onChange: next => {
              onChange(next)
              void save(group, field, next)
            },
          })
        )

      return () =>
        h('div', { class: 'm7a-user-page' }, [
          h(BasicInfoBlock, { panel }),
          h(
            ui.SectionCard,
            { variant: 'plain', title: text('Manage.label') ?? 'Hosting' },
            {
              default: () => [
                fieldFrame(
                  label('Info', 'InstallPath'),
                  h(antd.Input, {
                    value: installPath.value,
                    size: 'large',
                    readonly: true,
                    disabled: true,
                  })
                ),
                h('div', { class: 'm7a-inline' }, [
                  h(
                    antd.Button,
                    {
                      size: 'large',
                      type: 'primary',
                      ghost: true,
                      loading: busyAction.value === 'Manage.ConfigureClient',
                      disabled: disabled.value || !installPath.value,
                      onClick: () => void run('Manage', 'ConfigureClient'),
                    },
                    () => text('Manage.ConfigureClient.label') ?? 'Configure'
                  ),
                  h(
                    antd.Button,
                    {
                      size: 'large',
                      disabled: disabled.value,
                      onClick: () => panel.openScriptSettings(),
                    },
                    () => text('panel.editHostingSettings') ?? 'Hosting settings'
                  ),
                ]),
              ],
            }
          ),
          h(
            ui.SectionCard,
            { variant: 'plain', title: text('Target.label') ?? 'Task and workflow' },
            {
              default: () => {
                const rows = [
                  fieldFrame(
                    label('Info', 'TargetKind'),
                    h(antd.Segmented, {
                      value: targetKind.value,
                      disabled: disabled.value,
                      options: ['Task', 'Workflow'].map(kind => ({
                        value: kind,
                        label:
                          text(`Info.TargetKind.options.${kind}`) ?? kind,
                      })),
                      onChange: value => void save('Info', 'TargetKind', value),
                    })
                  ),
                ]
                if (targetKind.value === 'Task') {
                  rows.push(
                    selectField('Info', 'Task', draft.Task, options.tasks, value => {
                      draft.Task = value
                    }),
                    selectField(
                      'Info',
                      'Account',
                      draft.Account,
                      options.accounts,
                      value => {
                        draft.Account = value
                      }
                    )
                  )
                } else {
                  rows.push(
                    selectField(
                      'Info',
                      'Workflow',
                      draft.Workflow,
                      options.workflows,
                      value => {
                        draft.Workflow = value
                      }
                    )
                  )
                }
                if (optionError.value) {
                  rows.push(
                    h(antd.Alert, {
                      type: 'warning',
                      showIcon: true,
                      message: optionError.value,
                    })
                  )
                }
                return [h('div', { class: 'm7a-grid m7a-grid--target' }, rows)]
              },
            }
          ),
          h(NotifyBlock, { panel }),
        ])
    },
  })
})()
