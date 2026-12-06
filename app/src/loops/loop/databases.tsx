import React, {useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, Alert, FlatList, Pressable, Share, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../../safeArea';
import {ChevronRight, Columns3, Plus, Search, Share2, Table, X} from 'lucide-react-native';

import {errorText} from '../../api/loops';
import {DB_FORMAT_HELP, DB_FORMATS, DB_TYPES, DbField, ItemAction, LoopDb, loopsApi, showValue} from '../../api/loops';
import {ItemActions} from './itemActions';
import {Sheet, SheetRow} from '../../components/Sheet';
import {ErrorNote, Header, IconAction, Loading} from '../../components/ui';
import {useNav} from '../../nav';
import {useTheme} from '../../theme';
import {Button, Chip, Field, Heading, Note, Select} from './form';
import {SettingPage} from './pages';
import {LoopStore} from './store';

/**
 * A LOOP'S DATABASES (Gus's loop_db/, server/core/loop_dbs.py): named collections with a
 * schema, kept as files in the loop's folder. Every run is told the fields and adds to
 * them; the server checks each item and skips duplicates by the key.
 */

const dbLine = (db: LoopDb) =>
  `${DB_FORMATS[db.format] ?? db.format} · ${db.count} ${db.count === 1 ? 'item' : 'items'} · ${db.fields.length} fields`;

export function DatabasesPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const nav = useNav();
  const id = store.id;
  const [dbs, setDbs] = useState<LoopDb[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    try {
      setDbs(await loopsApi.dbs(id));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <SettingPage
      store={store}
      title="Databases"
      extra={<SchemaSheet open={creating} loopId={id} onClose={() => setCreating(false)} onSaved={load} />}>
      {() => (
        <>
          <Note text="What this loop collects. Every run is told the fields and adds to it." />
          {error ? (
            <Note error text={error} />
          ) : dbs === null ? (
            <ActivityIndicator color={t.accent} style={{marginTop: 16}} />
          ) : dbs.length === 0 ? (
            <Note text="None yet" />
          ) : null}
          <View style={{marginTop: 8, marginHorizontal: -16}}>
            {(dbs ?? []).map(db => (
              <Pressable
                key={db.name}
                accessibilityRole="button"
                accessibilityLabel={db.name}
                onPress={() => nav.push('db', () => <DbScreen loopId={id} db={db} onClose={load} />)}
                style={({pressed}) => ({
                  flexDirection: 'row',
                  alignItems: 'center',
                  paddingHorizontal: 16,
                  paddingVertical: 12,
                  backgroundColor: pressed ? t.surfaceHigh : 'transparent',
                })}>
                <Table color={t.muted} size={20} />
                <View style={{flex: 1, marginLeft: 14}}>
                  <Text numberOfLines={1} style={{color: t.text, fontSize: 16}}>
                    {db.name}
                  </Text>
                  <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
                    {dbLine(db)}
                  </Text>
                </View>
                <ChevronRight color={t.faint} size={20} />
              </Pressable>
            ))}
          </View>
          <View style={{marginTop: 16}}>
            <Button kind="outline" label="New database" disabled={!!error && dbs === null} onPress={() => setCreating(true)} />
          </View>
        </>
      )}
    </SettingPage>
  );
}

const slug = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^[^a-z0-9]+|-+$/g, '');

type FieldDraft = DbField & {k: number};
let fieldKey = 0;

/** Make a database, or change one's fields (its format is fixed once made). */
export function SchemaSheet({
  open,
  loopId,
  existing,
  onClose,
  onSaved,
  onDropped,
}: {
  open: boolean;
  loopId: string;
  existing?: LoopDb;
  onClose: () => void;
  onSaved: (db: LoopDb) => void;
  onDropped?: () => void;
}) {
  const t = useTheme();
  const editing = !!existing;
  const [name, setName] = useState('');
  const [about, setAbout] = useState('');
  const [format, setFormat] = useState('csv');
  const [fields, setFields] = useState<FieldDraft[]>([]);
  const [key, setKey] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setName(existing?.name ?? '');
    setAbout(existing?.description ?? '');
    setFormat(existing?.format ?? 'csv');
    setFields(
      existing
        ? existing.fields.map(f => ({...f, options: [...(f.options ?? [])], k: fieldKey++}))
        : [{name: 'name', type: 'text', required: true, k: fieldKey++}],
    );
    setKey([...(existing?.key ?? [])]);
    setError(null);
    setSaving(false);
  }, [open, existing]);

  const keyLocked = (existing?.count ?? 0) > 0;
  const patch = (k: number, p: Partial<FieldDraft>) => setFields(fs => fs.map(f => (f.k === k ? {...f, ...p} : f)));
  const canSave = !saving && (editing || slug(name).length > 0) && fields.every(f => f.name.trim().length > 0);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const names = new Set(fields.map(f => f.name.trim()));
      const saved = await loopsApi.saveDb(
        loopId,
        {
          name: editing ? existing!.name : slug(name),
          format,
          description: about.trim(),
          key: fields.map(f => f.name.trim()).filter(n => key.includes(n) && names.has(n)),
          fields: fields.map(f => ({
            name: f.name.trim(),
            type: f.type,
            required: f.required,
            description: (f.description ?? '').trim(),
            ...(f.type === 'choice' ? {options: f.options ?? []} : {}),
          })),
        },
        !editing,
      );
      onClose();
      onSaved(saved);
    } catch (e) {
      setSaving(false);
      setError(errorText(e));
    }
  };

  const drop = () =>
    Alert.alert(`Delete ${existing!.name}?`, `Its ${existing!.count} items and its schema are removed from the loop's folder. Git still has the last committed copy.`, [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          setSaving(true);
          try {
            await loopsApi.dropDb(loopId, existing!.name);
            onClose();
            onDropped?.();
          } catch (e) {
            setSaving(false);
            setError(errorText(e));
          }
        },
      },
    ]);

  return (
    <Sheet open={open} onClose={onClose} title={editing ? existing!.name : 'New database'}>
      <View style={{paddingHorizontal: 16}}>
        <Note text="Where this loop keeps what it collects. Runs add to it; duplicates are skipped." />
        {!editing && (
          <View style={{marginTop: 12}}>
            <Field label="Name" accessibilityLabel="Database name" value={name} onChangeText={setName} autoCapitalize="none" autoCorrect={false} placeholder="jobs" />
            {!!slug(name) && <Note text={`Saved as db/${slug(name)}`} />}
          </View>
        )}
        <View style={{marginTop: 12}}>
          <Field label="What it holds" value={about} onChangeText={setAbout} placeholder="Counselling jobs near Arlington" />
        </View>
        <View style={{marginTop: 12}}>
          <Select
            label="Stored as"
            title="Stored as"
            value={format}
            disabled={editing}
            options={Object.entries(DB_FORMATS).map(([value, label]) => ({value, label, detail: DB_FORMAT_HELP[value]}))}
            onChange={setFormat}
          />
          <Note text={DB_FORMAT_HELP[format] ?? ''} />
        </View>
        <Heading text="Fields" />
        <Note text={keyLocked ? 'The key cannot change now that it has items.' : 'Mark the fields that tell two items apart as the key.'} />
        {fields.map(f => {
          const n = f.name.trim();
          return (
            <View key={f.k} style={{marginTop: 12, padding: 12, borderRadius: 12, backgroundColor: t.bg}}>
              <View style={{flexDirection: 'row', alignItems: 'flex-end'}}>
                <View style={{flex: 1}}>
                  <Field
                    label="Field"
                    value={f.name}
                    autoCapitalize="none"
                    autoCorrect={false}
                    placeholder="company"
                    onChangeText={v => {
                      const next = v.replace(/[^A-Za-z0-9_]/g, '_');
                      setKey(ks => (ks.includes(n) ? [...ks.filter(x => x !== n), next.trim()] : ks));
                      patch(f.k, {name: next});
                    }}
                  />
                </View>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Remove this field"
                  disabled={fields.length === 1}
                  onPress={() => {
                    setKey(ks => ks.filter(x => x !== n));
                    setFields(fs => fs.filter(x => x.k !== f.k));
                  }}
                  style={{padding: 10, opacity: fields.length === 1 ? 0.3 : 1}}>
                  <X color={t.muted} size={18} />
                </Pressable>
              </View>
              <View style={{marginTop: 8}}>
                <Select
                  title="Type"
                  value={f.type}
                  options={Object.entries(DB_TYPES).map(([value, label]) => ({value, label}))}
                  onChange={v => patch(f.k, {type: v})}
                />
              </View>
              {f.type === 'choice' && (
                <View style={{marginTop: 8}}>
                  <Field
                    placeholder="Options, separated by commas"
                    defaultValue={(f.options ?? []).join(', ')}
                    onChangeText={v =>
                      patch(f.k, {
                        options: v
                          .split(',')
                          .map(o => o.trim())
                          .filter(Boolean),
                      })
                    }
                  />
                </View>
              )}
              <View style={{flexDirection: 'row', flexWrap: 'wrap', marginTop: 8}}>
                <Chip label="Required" on={f.required} onPress={() => patch(f.k, {required: !f.required})} />
                <Chip
                  label="Part of the key"
                  on={key.includes(n)}
                  disabled={keyLocked || !n}
                  onPress={() => setKey(ks => (ks.includes(n) ? ks.filter(x => x !== n) : [...ks, n]))}
                />
              </View>
            </View>
          );
        })}
        <Pressable
          accessibilityRole="button"
          onPress={() => setFields(fs => [...fs, {name: '', type: 'text', required: false, k: fieldKey++}])}
          style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 12}}>
          <Plus color={t.accent} size={18} />
          <Text style={{color: t.accent, fontWeight: '600', marginLeft: 6}}>Add a field</Text>
        </Pressable>
        {!!error && <Note error text={error} />}
        <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 12}}>
          {editing && <Button kind="text" danger label="Delete" disabled={saving} onPress={drop} />}
          <View style={{flex: 1}} />
          <Button label={editing ? 'Save' : 'Create'} busy={saving} disabled={!canSave} onPress={save} />
        </View>
      </View>
    </Sheet>
  );
}

const EXPORT_EXT: Record<string, string> = {csv: '.csv', json: '.json', jsonl: '.jsonl', sqlite: '.sqlite'};

/** One database's items, newest first: search, export to the share sheet, edit its fields. */
export function DbScreen({loopId, db: initial, onClose}: {loopId: string; db: LoopDb; onClose?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [db, setDb] = useState(initial);
  const [items, setItems] = useState<Record<string, unknown>[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [searching, setSearching] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [schema, setSchema] = useState(false);
  const [item, setItem] = useState<Record<string, unknown> | null>(null);
  const [actions, setActions] = useState<ItemAction[] | null>(null);

  const load = useCallback(
    async (query: string) => {
      try {
        const r = await loopsApi.dbItems(loopId, db.name, query.trim());
        setItems(r.items);
        setTotal(r.total);
        setError(null);
      } catch (e) {
        setError(errorText(e));
      }
    },
    [loopId, db.name],
  );

  useEffect(() => {
    load('');
    return () => onClose?.();
  }, [load, onClose]);

  // The loop's actions for this database (actions/ in its folder), for every item's sheet.
  useEffect(() => {
    loopsApi
      .actions(loopId, db.name)
      .then(setActions)
      .catch(() => setActions([]));
  }, [loopId, db.name]);

  const keyNames = db.key.length ? db.key : db.fields.slice(0, 1).map(f => f.name);
  const title = (it: Record<string, unknown>) => {
    const parts = keyNames.map(n => showValue(it[n])).filter(Boolean);
    return parts.length ? parts.join(' · ') : `(no ${keyNames.join(', ')})`;
  };
  const rest = (it: Record<string, unknown>) =>
    db.fields
      .filter(f => !keyNames.includes(f.name) && showValue(it[f.name]))
      .map(f => `${f.name}: ${showValue(it[f.name])}`)
      .join('\n');

  const exportAs = async (as: string) => {
    setExporting(false);
    try {
      const text = await loopsApi.exportDb(loopId, db.name, as);
      const file = `${db.name}${EXPORT_EXT[as === 'original' ? db.format : as] ?? ''}`;
      await Share.share({title: file, message: text});
    } catch (e) {
      Alert.alert(`Could not export ${db.name}`, errorText(e));
    }
  };

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={db.name}
        subtitle={`${DB_FORMATS[db.format] ?? db.format} · ${total} ${total === 1 ? 'item' : 'items'}${q.trim() ? ` matching “${q.trim()}”` : ''}`}
        actions={
          <>
            <IconAction icon={Share2} label="Export" onPress={() => setExporting(true)} />
            <IconAction icon={Search} label="Search" badge={q.trim() ? 1 : 0} onPress={() => setSearching(true)} />
            <IconAction icon={Columns3} label="Fields and format" onPress={() => setSchema(true)} />
          </>
        }
      />
      {items === null ? (
        error ? <ErrorNote text={error} onRetry={() => load(q)} /> : <Loading />
      ) : (
        <FlatList
          data={items}
          keyExtractor={(_, i) => String(i)}
          contentContainerStyle={{paddingBottom: insets.bottom + 96}}
          ListEmptyComponent={
            <Text style={{color: t.muted, padding: 24, textAlign: 'center'}}>
              {q.trim() ? 'No item matches.' : 'Nothing yet. The loop adds items here as it finds them.'}
            </Text>
          }
          renderItem={({item: it}) => (
            <Pressable
              onPress={() => setItem(it)}
              style={({pressed}) => ({paddingHorizontal: 16, paddingVertical: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
              <Text numberOfLines={1} style={{color: t.text, fontSize: 15, fontWeight: '500'}}>
                {title(it)}
              </Text>
              {!!rest(it) && (
                <Text numberOfLines={3} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
                  {rest(it)}
                </Text>
              )}
            </Pressable>
          )}
        />
      )}
      <Sheet open={searching} onClose={() => setSearching(false)} title="Search items">
        <View style={{paddingHorizontal: 16, paddingTop: 8}}>
          <Field
            accessibilityLabel="Search items"
            value={q}
            onChangeText={setQ}
            autoFocus
            autoCapitalize="none"
            placeholder="Anywhere in an item"
            returnKeyType="search"
            onSubmitEditing={() => {
              setSearching(false);
              load(q);
            }}
          />
          <View style={{flexDirection: 'row', marginTop: 12}}>
            <Button
              kind="text"
              label="Reset"
              onPress={() => {
                setQ('');
                setSearching(false);
                load('');
              }}
            />
            <View style={{flex: 1}} />
            <Button
              label="Search"
              onPress={() => {
                setSearching(false);
                load(q);
              }}
            />
          </View>
        </View>
      </Sheet>
      <Sheet open={exporting} onClose={() => setExporting(false)} title={`Export ${db.name}`}>
        {db.format !== 'sqlite' && (
          <SheetRow label={`As it is stored (${DB_FORMATS[db.format] ?? db.format})`} detail="The loop's own file" onPress={() => exportAs('original')} />
        )}
        {db.format !== 'csv' && <SheetRow label="Spreadsheet (CSV)" detail="Opens in Sheets, Numbers or Excel" onPress={() => exportAs('csv')} />}
        {db.format !== 'json' && <SheetRow label="JSON" detail="One array of items" onPress={() => exportAs('json')} />}
        {db.format !== 'jsonl' && <SheetRow label="JSON Lines" detail="One item per line" onPress={() => exportAs('jsonl')} />}
      </Sheet>
      <Sheet open={!!item} onClose={() => setItem(null)} title={item ? title(item) : ''}>
        {item &&
          [...db.fields.map(f => f.name), 'added_at']
            .filter(f => showValue(item[f]))
            .map(f => (
              <View key={f} style={{paddingHorizontal: 16, paddingVertical: 6}}>
                <Text style={{color: t.muted, fontSize: 12}}>{f}</Text>
                <Text selectable style={{color: t.text, fontSize: 15}}>
                  {f === 'added_at' && typeof item[f] === 'number'
                    ? new Date((item[f] as number) * 1000).toLocaleString()
                    : showValue(item[f])}
                </Text>
              </View>
            ))}
        {item && (
          <>
            <View style={{paddingHorizontal: 16, paddingTop: 12}}>
              <Heading text="Actions" />
            </View>
            <ItemActions
              loopId={loopId}
              db={db}
              item={item}
              title={title(item)}
              actions={actions}
              onStarted={() => setItem(null)}
            />
          </>
        )}
      </Sheet>
      <SchemaSheet
        open={schema}
        loopId={loopId}
        existing={db}
        onClose={() => setSchema(false)}
        onSaved={d => {
          setDb(d);
          load(q);
        }}
        onDropped={() => nav.pop()}
      />
    </View>
  );
}
