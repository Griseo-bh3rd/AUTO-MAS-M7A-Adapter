globalThis.__AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui, controls } = globalThis.__AUTO_MAS_HOST__
  const { computed, defineComponent, h, reactive, ref, watch } = vue

  const MAX_LIMIT = 9999

  return defineComponent({
    name: 'M7AScriptPanel',
    props: {
      panel: { type: Object, required: true },
    },
    setup(props) {
      const panel = props.panel

      // 词表缺失时返回 undefined，避免把原始键名渲染成说明文字。
      const text = key => {
        const value = panel.t(key)
        return value === key ? undefined : value
      }
      const label = (group, field) => ({
        text: text(`${group}.${field}.label`) ?? field,
        hint: text(`${group}.${field}.tip`),
        variant: 'form',
      })

      const disabled = computed(() => panel.locked.value || panel.busy.value)

      // 本地草稿：只保存时回写，丢失焦点或切换选项才提交。
      const draft = reactive({
        Name: '',
        Path: '',
        InstalledVersion: '',
        AutoUpdateMode: 'BeforeRun',
        Source: 'GitHub',
        Channel: 'stable',
        MirrorChyanCDK: '',
        LastResult: '',
        RunTimeLimit: 60,
        RunTimesLimit: 2,
        HardTimeLimit: 120,
      })

      function sync() {
        const values = panel.values.value ?? {}
        const info = values.Info ?? {}
        const update = values.Update ?? {}
        const run = values.Run ?? {}
        draft.Name = info.Name ?? ''
        draft.Path = info.Path ?? ''
        draft.InstalledVersion = info.InstalledVersion ?? ''
        draft.AutoUpdateMode = update.AutoUpdateMode ?? 'BeforeRun'
        draft.Source = update.Source ?? 'GitHub'
        draft.Channel = update.Channel ?? 'stable'
        draft.MirrorChyanCDK = update.MirrorChyanCDK ?? ''
        draft.LastResult = update.LastResult ?? ''
        draft.RunTimeLimit = run.RunTimeLimit ?? 60
        draft.RunTimesLimit = run.RunTimesLimit ?? 2
        draft.HardTimeLimit = run.HardTimeLimit ?? 120
      }

      watch(
        () => [panel.configRevision.value, panel.values.value],
        sync,
        { immediate: true, deep: true }
      )

      async function save(group, field, value) {
        const result = await panel.saveConfig([{ group, field, value }], 'commit')
        if (!result.ok) {
          panel.notify('error', result.message || text('panel.saveFailed') || 'Save failed')
        }
      }

      // 同一时刻只允许一个动作：宿主对触发器本身也会去重，这里做按钮级 loading。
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
      const actionLoading = (group, field) =>
        busyAction.value === `${group}.${field}`

      async function pickPath() {
        const result = await panel.pickPath({
          mode: 'folder',
          title: text('Info.Path.label'),
          defaultPath: draft.Path || undefined,
        })
        if (result?.path) {
          draft.Path = result.path
          await save('Info', 'Path', result.path)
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

      const numberField = (field, meta) =>
        fieldFrame(
          meta,
          h(antd.InputNumber, {
            value: draft[field],
            min: 1,
            max: MAX_LIMIT,
            precision: 0,
            size: 'large',
            class: 'm7a-number',
            disabled: disabled.value,
            'onUpdate:value': value => {
              if (typeof value === 'number') draft[field] = value
            },
            onBlur: () => void save('Run', field, draft[field]),
          })
        )

      const runActionButton = (group, field, type) =>
        h(
          antd.Button,
          {
            type,
            size: 'large',
            loading: actionLoading(group, field),
            disabled: disabled.value,
            onClick: () => void run(group, field),
          },
          () => text(`${group}.${field}.label`) ?? field
        )

      const readOnly = (value, meta) =>
        fieldFrame(
          meta,
          h(antd.Input, {
            value,
            size: 'large',
            disabled: true,
            readonly: true,
          })
        )

      const selectField = (group, field, value, choices, meta, onChange) =>
        fieldFrame(
          meta,
          h(antd.Select, {
            value,
            size: 'large',
            class: 'm7a-select',
            disabled: disabled.value,
            listHeight: controls.DEFAULT_DROPDOWN_LIST_HEIGHT,
            getPopupContainer: controls.resolvePluginPopupContainer,
            options: choices.map(choice => ({
              value: choice,
              label: text(`${group}.${field}.options.${choice}`) ?? choice,
            })),
            onChange: next => {
              onChange(next)
              void save(group, field, next)
            },
          })
        )

      return () =>
        h('div', { class: 'm7a-page' }, [
          h(
            ui.SectionCard,
            { variant: 'plain', title: text('Info.label') ?? 'Info' },
            {
              default: () => [
                h('div', { class: 'm7a-grid m7a-grid--name-path' }, [
                  fieldFrame(
                    label('Info', 'Name'),
                    h(antd.Input, {
                      value: draft.Name,
                      size: 'large',
                      disabled: disabled.value,
                      'onUpdate:value': value => {
                        draft.Name = value ?? ''
                      },
                      onBlur: () => void save('Info', 'Name', draft.Name),
                    })
                  ),
                  fieldFrame(
                    label('Info', 'Path'),
                    // 「查找安装」紧跟目录选择按钮，作为路径选择器的后续按钮。
                    h(
                      ui.PathPickerField,
                      {
                        modelValue: draft.Path,
                        mode: 'folder',
                        size: 'large',
                        placeholder: text('Info.Path.label') ?? 'Path',
                        pickLabel: text('panel.pickFolder') ?? 'Choose folder',
                        disabled: disabled.value,
                        'onUpdate:modelValue': value => {
                          draft.Path = value ?? ''
                        },
                        onPick: () => void pickPath(),
                      },
                      {
                        'after-pick': () =>
                          h(
                            antd.Button,
                            {
                              size: 'large',
                              loading: actionLoading('Action', 'Discover'),
                              disabled: disabled.value,
                              onClick: () => void run('Action', 'Discover'),
                            },
                            () => text('Action.Discover.label') ?? 'Discover'
                          ),
                      }
                    )
                  ),
                ]),
              ],
            }
          ),
          h(
            ui.SectionCard,
            { variant: 'plain', title: text('Update.label') ?? 'Update' },
            {
              default: () => [
                h('div', { class: 'm7a-grid m7a-grid--version' }, [
                  readOnly(draft.InstalledVersion, label('Info', 'InstalledVersion')),
                  h('div', { class: 'm7a-inline m7a-inline--update' }, [
                    runActionButton('Action', 'CheckUpdate', 'default'),
                    runActionButton('Action', 'Update', 'primary'),
                  ]),
                ]),
                h('div', { class: 'm7a-grid m7a-grid--two' }, [
                  selectField(
                    'Update',
                    'AutoUpdateMode',
                    draft.AutoUpdateMode,
                    ['Off', 'BeforeRun'],
                    label('Update', 'AutoUpdateMode'),
                    value => {
                      draft.AutoUpdateMode = value
                    }
                  ),
                  selectField(
                    'Update',
                    'Source',
                    draft.Source,
                    ['GitHub', 'MirrorChyan'],
                    label('Update', 'Source'),
                    value => {
                      draft.Source = value
                    }
                  ),
                  selectField(
                    'Update',
                    'Channel',
                    draft.Channel,
                    ['stable', 'beta'],
                    label('Update', 'Channel'),
                    value => {
                      draft.Channel = value
                    }
                  ),
                  fieldFrame(
                    label('Update', 'MirrorChyanCDK'),
                    h(antd.Input.Password, {
                      value: draft.MirrorChyanCDK,
                      size: 'large',
                      autocomplete: 'off',
                      disabled: disabled.value,
                      'onUpdate:value': value => {
                        draft.MirrorChyanCDK = value ?? ''
                      },
                      onBlur: () =>
                        void save('Update', 'MirrorChyanCDK', draft.MirrorChyanCDK),
                    })
                  ),
                  readOnly(draft.LastResult, label('Update', 'LastResult')),
                ]),
              ],
            }
          ),
          h(
            ui.SectionCard,
            { variant: 'plain', title: text('Run.label') ?? 'Run' },
            {
              default: () => [
                h('div', { class: 'm7a-grid m7a-grid--three' }, [
                  numberField('RunTimeLimit', label('Run', 'RunTimeLimit')),
                  numberField('RunTimesLimit', label('Run', 'RunTimesLimit')),
                  numberField('HardTimeLimit', label('Run', 'HardTimeLimit')),
                ]),
              ],
            }
          ),
        ])
    },
  })
})()
