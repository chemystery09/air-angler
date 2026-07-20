import numpy as np

import matplotlib.pyplot as plt

# Parameters
omega = 3  # You can adjust this value
d = 1
O_R = np.sqrt(omega**2 + (d)**2)
x = np.linspace(-0, 10, 1000)

# Calculate y = sin(Ω*x/2)^2 * Ω^-2
y = (np.sin(omega * x / 2)**2) * (omega**-2)
y2 = (np.sin(O_R * x / 2)**2) * (O_R**-2)

# Plot
plt.figure(figsize=(10, 6))
plt.plot(x, y, label='Ω_TDPT')
plt.plot(x, y2, label='Ω_R')
plt.ylim(-.1, .2)
plt.xlabel('t')
plt.ylabel('Amplitude')
plt.title('Plot of P_TDPT and P_R')
plt.grid(True)
plt.legend()
plt.show()