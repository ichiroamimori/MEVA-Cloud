"""Unit conversion for Common IK residuals; target generation is unchanged."""
import mink
import numpy as np


def reference_values(cfg):
    values = cfg.get('error_reference', {})
    distance = float(values.get('distance_mm', 10.0))
    angle = float(values.get('angle_deg', 1.0))
    if not np.isfinite(distance) or distance <= 0 or not np.isfinite(angle) or angle <= 0:
        raise ValueError('Error reference Distance (mm) and Angle (deg) must be finite and positive')
    return distance, angle


class NormalizedTask(mink.Task):
    def __init__(self, task, model, distance_mm, angle_deg):
        self.task = task
        distance_scale = 1000.0 / distance_mm
        angle_scale = 180.0 / np.pi / angle_deg
        kind = getattr(task, 'error_kind', None)
        if isinstance(task, mink.FrameTask):
            self.scale = np.array([distance_scale]*3 + [angle_scale]*3)
        elif isinstance(task, mink.PostureTask):
            self.scale = np.full(model.nv, angle_scale)
            for joint in range(model.njnt):
                if int(model.jnt_type[joint]) == 0:  # MuJoCo free joint: linear, then angular.
                    address = int(model.jnt_dofadr[joint])
                    self.scale[address:address+3] = distance_scale
        elif isinstance(task, mink.AxisAlignTask) or kind == 'direction':
            self.scale = np.full(len(task.cost), angle_scale)
        elif kind == 'distance':
            self.scale = np.full(len(task.cost), distance_scale)
        else:
            raise TypeError(f'Unknown IK error units: {type(task).__name__}')
        super().__init__(cost=np.asarray(task.cost).copy(), gain=task.gain, lm_damping=task.lm_damping)

    def compute_error(self, configuration):
        error = self.task.compute_error(configuration)
        # Collision/limit costs can depend on the current configuration.
        self.cost = np.asarray(self.task.cost).copy()
        self.gain = self.task.gain
        return self.scale * error

    def compute_jacobian(self, configuration):
        return self.scale[:, None] * self.task.compute_jacobian(configuration)


def normalized_tasks(tasks, model, distance_mm, angle_deg, cache):
    result = []
    for task in tasks:
        key = id(task)
        if key not in cache:
            cache[key] = NormalizedTask(task, model, distance_mm, angle_deg)
        result.append(cache[key])
    return result
