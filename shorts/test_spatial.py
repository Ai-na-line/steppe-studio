"""Run after compiling depth.so with the Dockerfile command."""
from math import pi,sqrt,isclose
from . import lab,spatial as s
from .api import Make
def test_models():
    assert s.fall('bridge',0)==0
    assert s.fall('bridge',1.24)==pi/2
    assert s.fall('tower',1.5,10)==0
    assert s.fall('tower',2,20)==pi/2
    assert s.water(1,0)==0 and s.water(-1,0)==1
    assert isclose(s.water(0,1),4/9) and s.water(2*sqrt(s.G),1)==0
    motion=s.shake()
    assert max(abs(motion[1]))>max(abs(motion[2]))
    assert max(abs(motion[2,-480:]))<.0001
    assert len(lab.episodes('film',1))==9
    for k in s.STUDIES:
        assert Make(kind=k,seed=1).kind==k
        assert lab.episodes(k,1)==[(k,0)]
        assert '3D' in lab.title(k,1)
        assert s.draw(k,9).size==(720,1280)
if __name__=='__main__':test_models();print('3D models OK')
