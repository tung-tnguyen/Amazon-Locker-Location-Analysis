"""Analytical correctness checks for costs, connectivity, and household allocation."""
import unittest

import numpy as np
from scipy.sparse import coo_matrix
from shapely.geometry import box, mapping

from locker_location.analysis.baseline import routed_distances, allocate_households, allowed


def graph(pairs,lengths,n):
    pairs=np.asarray(pairs)
    return coo_matrix((np.tile(lengths,2),(np.r_[pairs[:,0],pairs[:,1]],np.r_[pairs[:,1],pairs[:,0]])),shape=(n,n)).tocsr()


def snaps(edges,along,remaining,connector):
    return {k:np.asarray(v) for k,v in dict(edge=edges,along=along,remaining=remaining,connector=connector).items()}


class RoutingTests(unittest.TestCase):
    def test_same_segment_does_not_detour_through_an_endpoint(self):
        pairs=np.array([[0,1]])
        s=snaps([0],[4],[6],[3]);t=snaps([0],[6],[4],[2])
        result,_=routed_distances(graph(pairs,[10],2),pairs,s,t,np.array([True]))
        self.assertEqual(result[0],7)  # two meters along street + both connectors

    def test_connected_segment_and_disconnected_island(self):
        pairs=np.array([[0,1],[1,2],[3,4]])
        s=snaps([0],[8],[2],[0]);t=snaps([1,2],[1,1],[9,9],[0,0])
        result,_=routed_distances(graph(pairs,[10,10,10],5),pairs,s,t,np.array([True]))
        self.assertEqual(result[0],3)
        self.assertTrue(np.isinf(result[1]))

    def test_multiple_sources_take_minimum_seed_cost(self):
        pairs=np.array([[0,1],[1,2]])
        s=snaps([0,0],[1,9],[9,1],[0,0]);t=snaps([1],[1],[9],[0])
        result,_=routed_distances(graph(pairs,[10,10],3),pairs,s,t,np.array([True,True]))
        self.assertEqual(result[0],2)
        result,_=routed_distances(graph(pairs,[10,10],3),pairs,s,t,np.array([True,False]))
        self.assertEqual(result[0],10)

    def test_no_available_sources_is_unresolved(self):
        pairs=np.array([[0,1]])
        s=snaps([0],[1],[9],[0]);t=snaps([0],[2],[8],[0])
        result,_=routed_distances(graph(pairs,[10],2),pairs,s,t,np.array([False]))
        self.assertTrue(np.isinf(result[0]))

    def test_access_flags_do_not_override_explicit_foot_prohibition(self):
        self.assertFalse(allowed({'access':'yes','foot':'no'}))
        self.assertFalse(allowed({'access':'private'}))
        self.assertTrue(allowed({'access':'private','foot':'designated'}))
        self.assertFalse(allowed({'barrier':'gate','locked':'yes'}))
        self.assertFalse(allowed({'foot:conditional':'yes @ (sunrise-sunset)'}))


class AllocationTests(unittest.TestCase):
    def test_conservation_border_exclusion_and_missing_housing(self):
        features=[{'properties':{'GEOID':str(i)},'geometry':mapping(box(i,0,i+1,1))} for i in range(3)]
        neighborhoods=[{'geoid':'0','households':100,'whole_blockgroup_within_city':True},
                       {'geoid':'1','households':200,'whole_blockgroup_within_city':False},
                       {'geoid':'2','households':100,'whole_blockgroup_within_city':True}]
        blocks=[{'longitude':.2,'latitude':.5,'housing_units_2020':10},
                {'longitude':.8,'latitude':.5,'housing_units_2020':30},
                {'longitude':1.5,'latitude':.5,'housing_units_2020':20},
                {'longitude':2.5,'latitude':.5,'housing_units_2020':0}]
        weights,_,_,_,summary=allocate_households(blocks,neighborhoods,features)
        np.testing.assert_allclose(weights,[25,75,0,0])
        self.assertEqual(summary['modeled_households'],100)
        self.assertEqual(summary['primary_wholly_in_city_households'],200)
        self.assertEqual(summary['households_without_2020_housing_weights'],100)
        self.assertEqual(summary['excluded_border_blockgroups'],1)


if __name__=='__main__':unittest.main()
