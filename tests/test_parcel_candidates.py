"""Check overlap accounting, conservative screening, duplicate lineage, and routing."""
import unittest
import numpy as np
from scipy.sparse import coo_matrix
from shapely.geometry import box

from locker_location.analysis.portfolio import greedy_select,candidate_distances,deduplicate,screen_hosts
from locker_location.analysis.baseline import routed_distances


class CandidateTests(unittest.TestCase):
    def test_overlap_changes_second_choice(self):
        coverage=np.array([[True,True,False],[True,True,False],[False,False,True]])
        weights=np.array([100.,80.,60.])
        selected,reached,steps=greedy_select(coverage,weights,2)
        self.assertEqual(selected,[0,2])
        self.assertEqual(weights[reached].sum(),240)
        self.assertEqual([r['marginal_households'] for r in steps],[180,60])
        self.assertEqual(weights[np.any(coverage[[0,1]],axis=0)].sum(),180)

    def test_stops_when_no_remaining_gain(self):
        selected,_,_=greedy_select(np.array([[True,False],[True,False]]),np.array([10.,5.]),5)
        self.assertEqual(len(selected),1)

    def test_bounded_route_matches_reference(self):
        pairs=np.array([[0,1],[1,2]])
        graph=coo_matrix(([10.,10.,10.,10.],([0,1,1,2],[1,0,2,1])),shape=(3,3)).tocsr()
        source={k:np.array(v) for k,v in dict(edge=[0],along=[8.],remaining=[2.],connector=[1.]).items()}
        target={k:np.array(v) for k,v in dict(edge=[0,1],along=[7.,2.],remaining=[3.,8.],connector=[1.,1.]).items()}
        actual=candidate_distances(graph,pairs,source,0,target,100)
        expected,_=routed_distances(graph,pairs,source,target,np.array([True]))
        np.testing.assert_allclose(actual,expected)
        np.testing.assert_allclose(actual,[3,6])

    def test_same_address_merges_but_chain_branches_remain(self):
        def record(key,lon,number):
            return {'candidate_id':key,'longitude':lon,'latitude':42.35,'name':'Same Brand',
                    'address':number+' Example Road','reported_hours':None,
                    'tags':{'name':'Same Brand','addr:housenumber':number,'addr:street':'Example Road'},
                    'source_ids':[key],'merge_reasons':[]}
        rows=[record('node/1',-83.1,'10'),record('way/2',-83.1001,'10'),record('node/3',-83.0995,'12')]
        config={'same_address_merge_distance_m':60,'same_name_merge_distance_m':20,'coincident_merge_distance_m':1}
        cleaned,audit=deduplicate(rows,config)
        self.assertEqual(len(cleaned),2)
        self.assertTrue(any(set(r['source_ids'])=={'node/1','way/2'} for r in cleaned))
        self.assertEqual(sum(r['status']=='merged' for r in audit),1)

    def test_closed_private_and_outside_hosts_excluded(self):
        def feature(key,tags,coords=(-83.1,42.35)):
            return {'geometry':{'coordinates':coords},'properties':{'osm_type':'node','osm_id':key,'tags':tags}}
        records=[feature('1',{'shop':'convenience','name':'Store'}),
                 feature('2',{'shop':'convenience','name':'Former Store'}),
                 feature('3',{'amenity':'fuel','name':'Private','access':'private'}),
                 feature('4',{'shop':'convenience','name':'Outside'},(-80,40))]
        result,audit=screen_hosts(records,box(-84,42,-83,43),{'shops':['convenience'],'amenities':['fuel']})
        self.assertEqual(len(result),1)
        self.assertEqual(len(audit),3)
        self.assertIsNone(result[0]['host_approval'])
        self.assertIsNone(result[0]['revenue'])


if __name__=='__main__':unittest.main()
