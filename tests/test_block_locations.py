"""Check polygon stress points and size measurement on known geometries."""
import unittest
import numpy as np
import shapely
from shapely.geometry import box,Polygon,Point
from shapely.affinity import rotate

from locker_location.analysis.origin_sensitivity import dimensions,shift_inside,random_inside


class BlockLocationTests(unittest.TestCase):
    def test_rotated_block_dimensions(self):
        short,long=dimensions(rotate(box(0,0,100,200),37))
        self.assertAlmostEqual(short,100,places=7)
        self.assertAlmostEqual(long,200,places=7)

    def test_shift_stops_before_concave_gap(self):
        poly=Polygon([(0,0),(10,0),(10,10),(6,10),(6,4),(4,4),(4,10),(0,10)])
        point=shift_inside(poly,np.array([2.,8.]),(1,0))
        np.testing.assert_allclose(point,[3.6,8.])
        self.assertTrue(poly.covers(Point(point)))

    def test_shift_does_not_cross_polygon_hole(self):
        poly=box(0,0,10,10).difference(box(2,2,8,8))
        point=shift_inside(poly,np.array([1.,5.]),(1,0))
        np.testing.assert_allclose(point,[1.8,5.])

    def test_seeded_samples_are_inside_and_reproducible(self):
        poly=box(0,0,10,10).difference(box(2,2,8,8))
        first=random_inside(poly,20,np.random.default_rng(42))
        second=random_inside(poly,20,np.random.default_rng(42))
        np.testing.assert_array_equal(first,second)
        self.assertTrue(np.all(shapely.contains_xy(poly,first[:,0],first[:,1])))


if __name__=='__main__':unittest.main()
