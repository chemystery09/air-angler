import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import root_scalar
import matplotlib.pyplot as plt

# Thomas-Fermi equation: d²f/dx² = f^(3/2) / sqrt(x)
# Converted to system of first-order ODEs:
# df/dx = p
# dp/dx = f^(3/2) / sqrt(x)
pi= 3.141592653589793
r0 = 0.01  # Start away from r=0 to avoid singularity
r = np.linspace(r0, 1.5, 100)

C = 1 #(3/40) * (2 * pi)**2 * (3/pi)**.6666

def thomas_fermi_system(r, y):
    f, g = y
    dfdr = g
    dgdr = (C**(3/2)) * (f**(3/2)) * (r**(-1/2))
    return [dfdr, dgdr]

# Shooting function: returns difference from boundary condition
def shooting_function(s):
    # Initial conditions: y(0)=0, y'(0)=s
    sol = solve_ivp(thomas_fermi_system, [r0, 10], [1, s], t_eval=r)

    ys = sol.y[0]
    y_at_end = ys[-1]
    plt.plot(sol.t, ys, label=f"s={s}")
    plt.show()

    print(ys)

    if np.isnan(ys).any():
        # Find last valid index
        valid_mask = ~np.isnan(ys)
        if valid_mask.any():
            last_valid_idx = np.where(valid_mask)[0][-1]
            y_at_end = -last_valid_idx

    return y_at_end # We want y(10) = 0, so return y(10) - 0

# Find correct initial slope using root finding

print(shooting_function(-3), shooting_function(0))

#solution = root_scalar(shooting_function, bracket=[-3, 0])
#s_correct = solution.root

print("Correct initial slope y'(0) =", s_correct)

