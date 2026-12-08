"""Draw an example shortest walking route from the baseline network."""
from pathlib import Path
from unittest.mock import patch
import json

import numpy as np
from scipy.sparse import bmat, coo_matrix, csr_matrix
from scipy.sparse.csgraph import dijkstra

from locker_location.config import ROOT
from locker_location.pipeline import bundle
from locker_location.analysis import baseline

RESULTS = ROOT / 'data/processed/analysis'
OUT = ROOT / 'reports/figures/10_walking_route.png'


def read(path):
    return json.loads(path.read_text())


def reconstruct(block_index, target, source, include, pairs, xy, node_distances,
                predecessors, seed_owner, block_xy, locker_xy):
    """Recover the same endpoint/same-edge minimum as baseline.routed_distances."""
    edge = target['edge'][block_index]
    a, b = pairs[edge]
    via_a = node_distances[a] + target['along'][block_index]
    via_b = node_distances[b] + target['remaining'][block_index]
    current = int(a if via_a <= via_b else b)
    nodes = []
    while current != len(xy):
        if current < 0 or len(nodes) > len(xy):
            raise ValueError('Unreachable or cyclic predecessor path')
        nodes.append(current)
        current = int(predecessors[current])
    locker_index = seed_owner[nodes[-1]]
    distance = min(via_a, via_b) + target['connector'][block_index]
    direct = False
    for index in np.flatnonzero(include & (source['edge'] == edge)):
        same_edge_distance = (target['connector'][block_index] + source['connector'][index]
                              + abs(target['along'][block_index] - source['along'][index]))
        if same_edge_distance < distance:
            distance = same_edge_distance
            locker_index = int(index)
            direct = True
    target_projection = (xy[a] + (xy[b] - xy[a]) * target['along'][block_index]
                         / (target['along'][block_index] + target['remaining'][block_index]))
    sa, sb = pairs[source['edge'][locker_index]]
    source_projection = (xy[sa] + (xy[sb] - xy[sa]) * source['along'][locker_index]
                         / (source['along'][locker_index] + source['remaining'][locker_index]))
    street_path = np.vstack([target_projection, *([] if direct else xy[nodes]), source_projection])
    connector_distance = target['connector'][block_index] + source['connector'][locker_index]
    path_distance = (np.linalg.norm(np.diff(street_path, axis=0), axis=1).sum() + connector_distance)
    np.testing.assert_allclose(path_distance, distance, atol=1e-6, rtol=0)
    return {'locker_index': locker_index, 'distance': float(distance), 'street_path': street_path,
            'nodes': [] if direct else nodes, 'connector_distance': float(connector_distance),
            'household_point': block_xy[block_index], 'locker_point': locker_xy[locker_index]}


def build(output=OUT):
    source_dir = bundle()
    config = read(baseline.CONFIG)
    blocks = read(source_dir / 'detroit_blocks2020.json')
    lockers = read(source_dir / 'lockers.json')
    saved = {row['geoid']: row for row in read(RESULTS / 'baseline/block_coverage.json')}
    block_xy = baseline.project([[block['longitude'], block['latitude']] for block in blocks])
    locker_xy = baseline.project([[locker['longitude'], locker['latitude']] for locker in lockers])
    with patch.object(baseline, 'DATA', source_dir):
        graph, xy, pairs, lengths, segments, tree, _, network = baseline.build_network()
    target = baseline.snap(block_xy, tree, segments, lengths)
    source = baseline.snap(locker_xy, tree, segments, lengths)
    cap = config['primary_max_connector_m']
    include = source['connector'] <= cap
    if config['primary_access_scenario'] == 'source_flag_false_only':
        include &= np.array([locker['source_isRestricted'] is False for locker in lockers])
    seeds, seed_owner = {}, {}
    for index in np.flatnonzero(include):
        a, b = pairs[source['edge'][index]]
        for node, offset in [(a, source['along'][index]), (b, source['remaining'][index])]:
            cost = source['connector'][index] + offset
            if cost < seeds.get(int(node), np.inf):
                seeds[int(node)] = cost
                seed_owner[int(node)] = int(index)
    n = len(xy)
    seed_row = coo_matrix((list(seeds.values()), (np.zeros(len(seeds), dtype=int), list(seeds))), shape=(1, n)).tocsr()
    augmented = bmat([[graph, csr_matrix((n, 1))], [seed_row, csr_matrix((1, 1))]], format='csr')
    distances, predecessors = dijkstra(augmented, directed=True, indices=n, return_predecessors=True)
    # Choose a legible illustration, not a representative sample or a new site score.
    choices = []
    for index, block in enumerate(blocks):
        row = saved[block['geoid']]
        route = row.get('modeled_route_m')
        if (row['covered'] and 5 <= row['allocated_households'] <= 150 and route is not None
                and 500 <= route <= 780 and 15 <= target['connector'][index] <= cap):
            choices.append(index)
    choices.sort(key=lambda index: (abs(saved[blocks[index]['geoid']]['modeled_route_m'] - 650), blocks[index]['geoid']))
    candidates = []
    for index in choices[:200]:
        result = reconstruct(index, target, source, include, pairs, xy, distances, predecessors,
                             seed_owner, block_xy, locker_xy)
        locker = lockers[result['locker_index']]
        if not locker['within_detroit_city'] or len(result['nodes']) < 5:
            continue
        direct = np.linalg.norm(result['household_point'] - result['locker_point'])
        ratio = result['distance'] / direct
        if not 1.25 <= ratio <= 2.2:
            continue
        path = result['street_path']
        directions = np.diff(path, axis=0)
        directions = directions[np.linalg.norm(directions, axis=1) > 1e-7]
        unit = directions / np.linalg.norm(directions, axis=1)[:, None]
        turns = int((np.sum(unit[:-1] * unit[1:], axis=1) < .8).sum())
        if turns < 2:
            continue
        quality = abs(result['distance'] - 650) + 200 * abs(ratio - 1.5) + 6 * max(0, turns - 4)
        candidates.append((quality, index, result))
    if not candidates:
        raise ValueError('No suitable real route found for the illustration')
    _, index, result = min(candidates, key=lambda item: (item[0], blocks[item[1]]['geoid']))
    block, locker = blocks[index], lockers[result['locker_index']]
    np.testing.assert_allclose(result['distance'], saved[block['geoid']]['modeled_route_m'], atol=1e-6, rtol=0)
    # Independently use the pipeline distance function to verify the recovered route.
    expected, _ = baseline.routed_distances(graph, pairs, source,
        {key: value[[index]] for key, value in target.items()}, include)
    np.testing.assert_allclose(result['distance'], expected[0], atol=1e-6, rtol=0)
    speed = config['primary_walking_speed_m_min']
    direct = float(np.linalg.norm(result['household_point'] - result['locker_point']))
    metadata = {'block_geoid': block['geoid'], 'locker_id': locker['id'], 'locker_name': locker['name'],
                'distance_m': result['distance'], 'walking_minutes': result['distance'] / speed,
                'walking_speed_m_min': speed, 'street_distance_m': result['distance'] - result['connector_distance'],
                'household_connection_m': float(target['connector'][index]),
                'locker_connection_m': float(source['connector'][result['locker_index']]),
                'straight_line_distance_m': direct, 'max_connection_m': cap,
                'covered': True, 'network_nodes': network['nodes'], 'network_edges': network['edges'],
                'network_node_path': result['nodes'],
                'street_path_lonlat': (result['street_path'] / [baseline.SX, baseline.SY] + [baseline.LON0, baseline.LAT0]).tolist(),
                'household_lonlat': [block['longitude'], block['latitude']],
                'locker_lonlat': [locker['longitude'], locker['latitude']],
                'selection_note': 'Illustrative covered route chosen for legibility; not a typical-route or demand estimate.'}
    if metadata['household_connection_m'] > cap or metadata['locker_connection_m'] > cap:
        raise ValueError('Example violates the primary connection limit')
    if direct > result['distance'] + 1e-6:
        raise ValueError('Walking route shorter than direct distance')
    render(result, metadata, xy, pairs, output)
    return metadata


def render(result, metadata, xy, pairs, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.patheffects as effects
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import FancyBboxPatch
    ink, teal, orange, muted = '#172D3B', '#087F83', '#D96C22', '#536879'
    route = result['street_path']
    extent = np.vstack([route, result['household_point'], result['locker_point']])
    low, high = extent.min(axis=0), extent.max(axis=0)
    center = (low + high) / 2
    span = max(*(high - low), 450) + 230
    west, south = center - span / 2
    east, north = center + span / 2
    segments = xy[pairs]
    local = ((segments[:, :, 0].max(axis=1) >= west) & (segments[:, :, 0].min(axis=1) <= east)
             & (segments[:, :, 1].max(axis=1) >= south) & (segments[:, :, 1].min(axis=1) <= north))
    fig = plt.figure(figsize=(8.0, 8.8), facecolor='white')
    fig.text(.055, .96, 'Example walking route', fontsize=20, weight='bold', color=ink, va='top')
    ax = fig.add_axes([.035, .095, .93, .80], facecolor='#F5F8FA')
    ax.add_collection(LineCollection(segments[local], colors='#D5DFE5', linewidths=1.35, zorder=1))
    ax.plot(route[:, 0], route[:, 1], color=teal, lw=4, solid_capstyle='round', zorder=3,
            path_effects=[effects.Stroke(linewidth=6.5, foreground='white'), effects.Normal()])
    for start, finish in [(result['household_point'], route[0]), (route[-1], result['locker_point'])]:
        ax.plot([start[0], finish[0]], [start[1], finish[1]], '--', color=orange, lw=2.5, zorder=4)
        ax.scatter(*finish, s=26, color=orange, edgecolor='white', lw=.7, zorder=5)
    ax.scatter(*result['household_point'], s=115, color=ink, edgecolor='white', lw=1.5, zorder=6)
    ax.scatter(*result['locker_point'], s=245, marker='*', color=orange, edgecolor='white', lw=1.1, zorder=6)
    ax.annotate('Block point', result['household_point'], xytext=(12, 12), textcoords='offset points',
                fontsize=12, weight='bold', color=ink, bbox={'facecolor': 'white', 'edgecolor': 'none', 'alpha': .92, 'pad': 3}, zorder=7)
    ax.annotate('Existing locker', result['locker_point'], xytext=(12, -22), textcoords='offset points',
                fontsize=12, weight='bold', color=ink, bbox={'facecolor': 'white', 'edgecolor': 'none', 'alpha': .92, 'pad': 3}, zorder=7)
    scale_x, scale_y = west + span * .08, south + span * .08
    ax.plot([scale_x, scale_x + 100], [scale_y, scale_y], color=ink, lw=2)
    ax.text(scale_x + 50, scale_y - span * .025, '100 m', ha='center', va='top', fontsize=11, color=muted)
    ax.annotate('N', xy=(.08, .95), xytext=(.08, .84), xycoords='axes fraction', ha='center', color=ink, fontsize=12,
                arrowprops={'arrowstyle': '->', 'color': ink, 'lw': 1.5})
    ax.set(xlim=(west, east), ylim=(south, north), aspect='equal'); ax.set_axis_off()
    # Route distance and walking-time annotations.
    ax.add_patch(FancyBboxPatch((.65, .665), .33, .32,
                               boxstyle='round,pad=0.012', facecolor='white',
                               edgecolor='#DCE4E9', linewidth=1,
                               transform=ax.transAxes, zorder=8))
    ax.text(.68, .93, 'Walking distance', transform=ax.transAxes, fontsize=11, color=muted, zorder=9)
    ax.text(.68, .855, f"{metadata['distance_m']:,.0f} m", transform=ax.transAxes,
            fontsize=25, color=ink, weight='bold', zorder=9)
    ax.text(.68, .785, 'Walking time', transform=ax.transAxes, fontsize=11, color=muted, zorder=9)
    ax.text(.68, .71, f"{metadata['walking_minutes']:.1f} min", transform=ax.transAxes,
            fontsize=25, color=teal, weight='bold', zorder=9)
    handles = [Line2D([], [], color='#D5DFE5', lw=2, label='Mapped network'),
               Line2D([], [], color=teal, lw=3, label='Walking path'),
               Line2D([], [], color=orange, lw=2, ls='--', label='Point connections')]
    fig.legend(handles=handles, loc='lower center', bbox_to_anchor=(.5, .025), ncol=3, frameon=False, fontsize=10)
    output = Path(output); output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, bbox_inches='tight', pad_inches=.18)
    plt.close(fig)


def main():
    print(json.dumps(build(), indent=2))


if __name__ == '__main__':
    main()
