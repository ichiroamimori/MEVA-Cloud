import unittest
import mink
import mujoco
import numpy as np
from server.retarget.error_reference import NormalizedTask, reference_values
from server.retarget.mapping_tasks import RelativeDirectionTask
from server.retarget.ik_solver import JointLimitAvoidanceTask

class ErrorReferenceTests(unittest.TestCase):
    def setUp(self):
        self.model=mujoco.MjModel.from_xml_string('''<mujoco><worldbody><body name="root"><freejoint/><geom size=".1" mass="1"/><body name="leg" pos="0 0 -.5"><joint name="knee" axis="0 1 0" range="-90 90"/><geom size=".1" mass="1"/><body name="tip" pos="0 0 -.5"><geom size=".1" mass="1"/></body></body></body></worldbody></mujoco>''')
        self.conf=mink.Configuration(self.model)
    def test_defaults_and_invalid_values(self):
        self.assertEqual(reference_values({}),(10,1))
        for value in [0,-1,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):reference_values({'error_reference':{'distance_mm':value}})
    def test_one_cm_and_one_degree_have_equal_normalized_norm(self):
        position=mink.FrameTask('root','body',position_cost=1,orientation_cost=0)
        position.set_target(mink.SE3.from_translation(np.array([.01,0,0])))
        rotation=mink.FrameTask('root','body',position_cost=0,orientation_cost=1)
        rotation.set_target(mink.SE3.from_rotation_and_translation(mink.SO3.exp(np.array([0,0,np.pi/180])),np.zeros(3)))
        a=NormalizedTask(position,self.model,10,1);b=NormalizedTask(rotation,self.model,10,1)
        self.assertAlmostEqual(np.linalg.norm(a.compute_error(self.conf)[:3]),1)
        self.assertAlmostEqual(np.linalg.norm(b.compute_error(self.conf)[3:]),1)
    def test_direction_jacobian_remains_derivative_of_normalized_error(self):
        raw=RelativeDirectionTask('root','tip',cost=.8,gain=.2);raw.set_target([.2,0,-1])
        task=NormalizedTask(raw,self.model,10,1);q=self.conf.q.copy();jac=task.compute_jacobian(self.conf)
        for index in range(self.model.nv):
            delta=np.zeros(self.model.nv);delta[index]=1e-6
            plus=q.copy();minus=q.copy();mujoco.mj_integratePos(self.model,plus,delta,1);mujoco.mj_integratePos(self.model,minus,delta,-1)
            self.conf.update(plus);eplus=task.compute_error(self.conf);self.conf.update(minus);eminus=task.compute_error(self.conf)
            np.testing.assert_allclose((eplus-eminus)/2e-6,jac[:,index],atol=1e-6)
        self.conf.update(q);self.assertEqual(task.gain,.2)
    def test_axis_one_degree_is_nearly_one_and_distance_does_not_affect_it(self):
        raw=mink.AxisAlignTask('root','body',axis=[1,0,0]);raw.set_target([np.cos(np.pi/180),np.sin(np.pi/180),0])
        a=NormalizedTask(raw,self.model,10,1);b=NormalizedTask(raw,self.model,1,1)
        self.assertAlmostEqual(np.linalg.norm(a.compute_error(self.conf)),1,places=4)
        np.testing.assert_allclose(a.compute_error(self.conf),b.compute_error(self.conf))
    def test_dynamic_limit_cost_is_preserved(self):
        task=JointLimitAvoidanceTask(self.model,{'enabled':True,'default':{'limit_zone_percent':10,'base_cost':.01,'max_cost':.2}})
        q=self.conf.q.copy();q[-1]=np.deg2rad(89);self.conf.update(q);task.update_from_configuration(self.conf)
        wrapped=NormalizedTask(task,self.model,10,1);wrapped.compute_error(self.conf)
        np.testing.assert_allclose(wrapped.cost,task.cost)
        self.assertGreater(wrapped.cost[-1],0)
    def test_qp_error_and_jacobian_scale_together(self):
        raw=mink.FrameTask('root','body',position_cost=1,orientation_cost=1);raw.set_target(mink.SE3.from_translation(np.array([.01,0,0])))
        wrapped=NormalizedTask(raw,self.model,10,1)
        j,e,mu=wrapped.compute_qp_residual(self.conf)
        np.testing.assert_allclose(j[:3],raw.compute_jacobian(self.conf)[:3]*100)
        self.assertAlmostEqual(np.linalg.norm(e),1)
        h,c=wrapped.compute_qp_objective(self.conf)
        np.testing.assert_allclose(h,j.T@j);np.testing.assert_allclose(c,-e@j)

if __name__=='__main__':unittest.main()
