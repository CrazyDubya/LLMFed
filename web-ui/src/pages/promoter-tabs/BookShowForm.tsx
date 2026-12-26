import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api, type ShowPreset, type ShowSummary } from '../../api/client';
import { formatDollars } from '../../utils/currency';
import { getErrorMessage } from '../../utils/errors';

const fieldClass = 'w-full rounded border border-gray-700 bg-surface p-2 text-sm text-white';

const showTypes = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'ppv', label: 'PPV' },
  { value: 'special', label: 'Special' },
  { value: 'house_show', label: 'House show' },
];

function describePreset(preset: ShowPreset) {
  const type = showTypes.find(option => option.value === preset.show_type)?.label ?? preset.show_type;
  const count = preset.slots.length;
  return `${preset.name} — ${type} · ${preset.venue?.trim() || 'No venue'} · ${count} ${count === 1 ? 'slot' : 'slots'}`;
}

function labelPresets(presets: ShowPreset[]) {
  const names = new Map<string, number>();
  const descriptions = new Map<string, number>();
  const rows = presets.map(preset => {
    const description = describePreset(preset);
    names.set(preset.name, (names.get(preset.name) ?? 0) + 1);
    descriptions.set(description, (descriptions.get(description) ?? 0) + 1);
    return { preset, description };
  });
  const ordinals = new Map<string, number>();
  return rows.map(({ preset, description }) => {
    if ((descriptions.get(description) ?? 0) > 1) {
      const ordinal = (ordinals.get(description) ?? 0) + 1;
      ordinals.set(description, ordinal);
      description += ` (#${ordinal})`;
    }
    return { preset, description, label: names.get(preset.name) === 1 ? preset.name : description };
  });
}

export default function BookShowForm({
  id, federationId, worldId, currentDate, defaultName, defaultVenue, refreshShows, visible,
}: {
  federationId: string;
  /** With a world, a split promotion can pick which brand's show this is. */
  worldId?: string;
  currentDate: string;
  defaultName: string;
  defaultVenue: string;
  refreshShows: () => Promise<unknown>;
  visible: boolean;
  id?: string;
}) {
  const queryClient = useQueryClient();
  const queryKey = ['show-presets', federationId];
  const presets = useQuery({
    queryKey,
    queryFn: ({ signal }) => api.listShowPresets(federationId, signal),
    enabled: visible,
  });
  const brands = useQuery({
    queryKey: ['brands', worldId],
    queryFn: ({ signal }) => api.getBrands(worldId as string, signal),
    enabled: visible && !!worldId,
  });
  const brandOptions = brands.data && Array.isArray(brands.data.brands) ? brands.data.brands : [];
  const [brandId, setBrandId] = useState('');
  const [presetId, setPresetId] = useState('');
  const [name, setName] = useState<string>();
  const [type, setType] = useState('weekly');
  const [venue, setVenue] = useState<string>();
  const [region, setRegion] = useState('');
  const [capacity, setCapacity] = useState('5000');
  const [date, setDate] = useState<string>();
  const [pending, setPending] = useState<'book' | 'delete' | null>(null);
  const [bookedShow, setBookedShow] = useState<Pick<ShowSummary, 'id' | 'name'> & { clash_warning?: string | null } | null>(null);
  const inFlight = useRef(false);
  const [error, setError] = useState('');
  const presetOptions = labelPresets(presets.data ?? []);
  const selectedOption = presetOptions.find(({ preset }) => preset.id === presetId);
  const selected = selectedOption?.preset;
  const showName = name ?? defaultName;
  const showVenue = venue ?? defaultVenue;
  const showDate = date ?? currentDate;
  const showCapacity = Number(capacity);
  const markets = useQuery({
    queryKey: ['venue-markets', federationId, currentDate],
    queryFn: ({ signal }) => api.listVenueMarkets(federationId, signal),
    enabled: visible && type !== 'ppv',
  });
  const market = markets.data?.find(item => item.region === region);
  const room = market?.tiers.find(tier => tier.suggested_capacity === showCapacity && tier.venues.includes(showVenue));
  const costTier = market?.tiers.findLast(tier => showCapacity >= tier.min_capacity);
  const valid = showName.trim().length > 0 && showName.length <= 100 &&
    showVenue.length <= 100 && Number.isInteger(showCapacity) &&
    showCapacity >= 100 && showCapacity <= 100000 &&
    showDate >= currentDate && (!presetId || selected);

  function selectPreset(id: string) {
    const preset = presets.data?.find(item => item.id === id);
    setPresetId(preset?.id ?? '');
    setName(preset?.name);
    setType(preset?.show_type ?? 'weekly');
    setVenue(preset ? preset.venue ?? '' : undefined);
    setRegion(preset?.region ?? '');
    setCapacity(String(preset?.capacity ?? 5000));
  }

  function selectMarket(nextRegion: string) {
    const catalogVenue = markets.data?.some(item => item.tiers.some(tier => tier.venues.includes(showVenue)));
    const nextMarket = markets.data?.find(item => item.region === nextRegion);
    if (catalogVenue && !nextMarket?.tiers.some(tier => tier.venues.includes(showVenue))) {
      setVenue(undefined);
    }
    setRegion(nextRegion);
  }

  async function perform(action: 'book' | 'delete', operation: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(action);
    setError('');
    try {
      await operation();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setPending(null);
    }
  }

  return (
    <form id={id} hidden={!visible} className="mt-6 space-y-3 scroll-mt-4 rounded-lg border border-gray-800 bg-panel p-4"
      onSubmit={event => {
        event.preventDefault();
        if (!valid) return;
        void perform('book', async () => {
          const created = await api.createShow(federationId, {
            name: showName, show_type: type, venue: showVenue, capacity: showCapacity,
            game_date: showDate, preset_id: selected?.id,
            region: type === 'ppv' ? undefined : region || (selected?.region ? null : undefined),
            ...(brandId && brandOptions.some(b => b.id === brandId) ? { brand_id: brandId } : {}),
          });
          setBookedShow(created);
          await refreshShows();
        });
      }}>
      <h2 className="text-lg font-semibold text-white">Book a new show</h2>
      <fieldset disabled={pending !== null} className="space-y-3">
        <label className="block space-y-1 text-sm text-gray-300">
          <span>Show preset</span>
          <select id="show-preset" className={fieldClass} value={presetId}
            onChange={event => selectPreset(event.target.value)} aria-describedby="show-preset-hint">
            <option value="">No preset</option>
            {presetOptions.map(({ preset, label }) => <option key={preset.id} value={preset.id}>{label}</option>)}
          </select>
        </label>
        {selectedOption && <div className="flex flex-wrap items-center justify-between gap-2">
          <p id="selected-show-preset" className="min-w-0 flex-1 text-sm text-gray-300 [overflow-wrap:anywhere]">
            <span className="text-gray-400">Selected preset:</span>{' '}{selectedOption.description}
          </p>
          <button type="button" aria-describedby="selected-show-preset"
            className="shrink-0 rounded border border-red-900 px-3 py-2 text-sm text-red-300"
            onClick={() => void perform('delete', async () => {
              await api.deleteShowPreset(federationId, selectedOption.preset.id);
              selectPreset('');
              await queryClient.invalidateQueries({ queryKey });
            })}>
            {pending === 'delete' ? 'Deleting…' : 'Delete Preset'}
          </button>
        </div>}
        <p id="show-preset-hint" className="text-xs text-gray-400">
          {selected
            ? `${selected.slots.length} empty segment ${selected.slots.length === 1 ? 'slot' : 'slots'} will be copied. The date is yours to choose.`
            : 'Save a show as a preset from its Card Builder to reuse its setup and empty segment slots.'}
        </p>
        {presets.isError && <p role="alert" className="text-sm text-red-400">
          Presets could not be loaded.{' '}
          <button type="button" className="underline" onClick={() => void presets.refetch()}>Retry</button>
        </p>}
        {presetId && !selected && !presets.isPending && <p role="alert" className="text-sm text-red-400">
          This preset is no longer available.{' '}
          <button type="button" className="underline" onClick={() => selectPreset('')}>Clear Preset</button>
        </p>}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="space-y-1 text-sm text-gray-300">
            <span>Show name</span>
            <input id="show-name" className={fieldClass} value={showName} maxLength={100} required
              onChange={event => setName(event.target.value)} />
          </label>
          <label className="space-y-1 text-sm text-gray-300">
            <span>Show type</span>
            <select className={fieldClass} value={type} onChange={event => setType(event.target.value)}>
              {showTypes.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="space-y-1 text-sm text-gray-300">
            <span>Venue</span>
            <input className={fieldClass} value={showVenue} maxLength={100} onChange={event => setVenue(event.target.value)} />
          </label>
          <label className="space-y-1 text-sm text-gray-300">
            <span>Capacity</span>
            <input className={fieldClass} type="number" min={100} max={100000} required value={capacity}
              onChange={event => setCapacity(event.target.value)} />
          </label>
          <label className="space-y-1 text-sm text-gray-300">
            <span>Show date</span>
            <input id="show-date" className={fieldClass} type="date" min={currentDate} required
              value={showDate} aria-describedby="show-date-hint" onChange={event => setDate(event.target.value)} />
          </label>
        </div>
        {type !== 'ppv' && (
          <div className="space-y-2">
            {markets.data?.length ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1 text-sm text-gray-300">
                  <span>Market</span>
                  <select className={fieldClass} value={region} onChange={event => selectMarket(event.target.value)}>
                    <option value="">No market (free-text venue)</option>
                    {markets.data.map(item => <option key={item.region} value={item.region}>
                      {item.region}{item.is_home_region ? ' (home)' : ''} · {item.regional_strength}/100 demand
                    </option>)}
                  </select>
                </label>
                {market && <label className="space-y-1 text-sm text-gray-300">
                  <span>Suggested venue</span>
                  <select className={fieldClass} value={room ? showVenue : ''} onChange={event => {
                    const name = event.target.value;
                    const tier = market.tiers.find(item => item.venues.includes(name));
                    setVenue(name);
                    if (tier) setCapacity(String(tier.suggested_capacity));
                  }}>
                    <option value="">Enter venue manually</option>
                    {market.tiers.map(tier => <optgroup key={tier.tier} label={tier.tier}>
                      {tier.venues.map(name => <option key={name} value={name}>{name}</option>)}
                    </optgroup>)}
                  </select>
                </label>}
              </div>
            ) : markets.isError ? (
              <p role="alert" className="text-sm text-red-400">
                Markets could not be loaded.{' '}
                <button type="button" className="underline" onClick={() => void markets.refetch()}>Retry</button>
              </p>
            ) : (
              <p className="text-xs text-gray-400">
                {markets.isPending ? 'Loading markets…' : 'No markets available.'}
              </p>
            )}
            {market && <p className="text-sm text-gray-300">
              Demand: {market.regional_strength}/100
              {costTier && Number.isInteger(showCapacity) && showCapacity >= 100 && showCapacity <= 100000 &&
                ` · Estimated room cost: ${formatDollars(costTier.venue_cost)}`}
            </p>}
            {market?.crowd_memory && market.crowd_memory.fill_change !== 0 && (
              <p className="text-xs text-gray-400" data-testid="crowd-memory">
                This crowd remembers {market.crowd_memory.show} ({market.crowd_memory.rating.toFixed(1)} stars,
                {' '}{market.crowd_memory.days_ago} days ago):{' '}
                {market.crowd_memory.fill_change > 0 ? 'easier' : 'harder'} to fill, about
                {' '}{Math.abs(Math.round(market.crowd_memory.fill_change * 100))}% of the room.
              </p>
            )}
            {market?.favorites && market.favorites.length > 0 && (
              <p className="mt-1 text-xs text-gray-400">
                This crowd has adopted {market.favorites.join(', ')}. Book them and the building answers.
              </p>
            )}
            {market?.saturation && market.saturation.fill_change < 0 && (
              <p className="text-xs text-amber-300" data-testid="market-saturation">
                {market.saturation.shows} shows in {market.saturation.region} in the last 30 days: the crowd is
                {' '}stretched, about {Math.abs(Math.round(market.saturation.fill_change * 100))}% of the room harder to fill.
              </p>
            )}
          </div>
        )}
        <p id="show-date-hint" className="text-xs text-gray-400">Choose {currentDate} or later.</p>
        {brandOptions.length > 0 && <label className="block space-y-1 text-sm text-gray-300">
          <span>Brand</span>
          <select id="show-brand" className={fieldClass} value={brandId} aria-describedby="show-brand-hint"
            onChange={event => setBrandId(event.target.value)}>
            <option value="">Whole roster (supershow)</option>
            {brandOptions.map(b => <option key={b.id} value={b.id}>{b.name}: {b.show_name}, {b.day_name}s</option>)}
          </select>
          <span id="show-brand-hint" className="block text-xs text-gray-400">
            A brand&apos;s show can only book that brand&apos;s wrestlers and new signings.
          </span>
        </label>}
      </fieldset>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      {bookedShow?.id && <p role="status" className="text-sm text-green-400">
        Booked {bookedShow.name}.{' '}
        <Link to={`/show/${bookedShow.id}/book`} className="text-amber-300 underline">Build Card</Link>
      </p>}
      {bookedShow?.clash_warning && <p className="text-sm text-amber-300" data-testid="ppv-clash">{bookedShow.clash_warning}</p>}
      <div className="flex justify-end">
        <button type="submit" disabled={pending !== null || !valid}
          className="rounded bg-amber-600 px-4 py-2 text-sm text-white enabled:hover:bg-amber-500 disabled:bg-gray-700">
          {pending === 'book' ? 'Booking Show...' : 'Book New Show'}
        </button>
      </div>
    </form>
  );
}
