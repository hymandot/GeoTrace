# GeoTrace technical paper

## Purpose and coordinate model

A GPS receiver reports positions on the WGS84 reference ellipsoid. Latitude and longitude are angles, so differences in degrees cannot be treated as Euclidean displacements in metres. GeoTrace uses the first observed WGS84 longitude and latitude as the origin of an ellipsoidal azimuthal equidistant (AEQD) projection. PyProj uses explicit longitude–latitude ordering in WGS84. Every sample is represented in local easting and northing in metres using double precision. The projection preserves radial geodesic distance and azimuth from its origin. Pairwise projected distances away from the origin can differ from ellipsoidal geodesic distances.

The app rejects projections that fail, produce non-finite results, or put raw or corrected positions outside a 250 km radius. This covers regional tracks that cross the antimeridian and keeps planar distortion limited. Great-circle routes, global tracks, and altitude require a different model. The forward and inverse transformations use local PROJ data with network access disabled. Distance and speed statistics use WGS84 ellipsoidal geodesics on inverse-projected estimates, so reported distances do not rely on lengths drawn in the local plane.

## Bayesian state estimation

For each continuous time block, the state is $mathbf{x}_k = [e_k,n_k,v_{e,k},v_{n,k}]^mathsf{T}$. The state transition maintains the current velocity over each actual interval $Delta t_k=t_k-t_{k-1}$. White acceleration noise permits changes in velocity. Observations $mathbf{z}_k=[e^{obs}_k,n^{obs}_k]^mathsf{T}$ measure position. The matrices are

$$
F_k = \begin{bmatrix} I_2 & \Delta t_k I_2 \\ 0 & I_2 \end{bmatrix},
\qquad Q_k = q\begin{bmatrix}
(\Delta t_k^3/3) I_2 & (\Delta t_k^2/2) I_2 \\
(\Delta t_k^2/2) I_2 & \Delta t_k I_2
\end{bmatrix},
\qquad H = \begin{bmatrix} I_2 & 0 \end{bmatrix},
\qquad R = \sigma^2 I_2.
$$

Here $q$ is continuous white acceleration spectral density in m²/s³ and $\sigma$ is measurement standard deviation per position axis in metres. $P$ is the covariance of state estimation error under the model. Its diagonal records variances, and off-diagonal entries account for correlated position and velocity error. The initial mean uses the first observed position and zero velocity. Initial position variance is $\sigma^2$ per axis. Initial velocity variance is $\max(2,v_\text{limit}/2)^2$ per axis with speeds in m/s.

With linear dynamics and independent Gaussian process and measurement noise, Kalman prediction propagates the previous Gaussian posterior and a measurement update conditions the predicted Gaussian on the new observation.

$$
\hat{x}_{k|k-1}=F_k\hat{x}_{k-1|k-1},
\qquad P_{k|k-1} = F_k P_{k-1|k-1}F_k^\mathsf{T}+Q_k.
$$

The residual $\nu_k=z_k-H\hat{x}_{k|k-1}$ is the innovation. Its predicted covariance is $S_k=HP_{k|k-1}H^\mathsf{T}+R$. GeoTrace uses a Cholesky solve for the squared Mahalanobis distance $d_k^2=\nu_k^\mathsf{T}S_k^{-1}\nu_k$. Under the correctly specified Gaussian model and a fixed known initialization, this statistic is nominally $\chi^2_2$. The gate rejects an observation when $d_k^2 > -2\log(1-p)$ for configured acceptance probability $p$. At $p=0.997$ the cutoff is about 11.62. The first observation initializes the state without an innovation test. Model mismatch, serially correlated noise and conditioning on past gated decisions can change the observed rejection rate.

For an accepted observation, the update gain is $K_k=P_{k|k-1}H^\mathsf{T}S_k^{-1}$ and $\hat{x}_{k|k}=\hat{x}_{k|k-1}+K_k\nu_k$. The Joseph form limits round-off loss of positive semidefiniteness.

$$
P_{k|k}=(I-K_kH)P_{k|k-1}(I-K_kH)^\mathsf{T}+K_kRK_k^\mathsf{T}.
$$

Missing and gated positions use the predicted state and covariance. The implementation uses linear solves for each apparent inverse, symmetrizes covariance after matrix updates and surfaces failed factorizations as analysis errors. Innovation gating changes the update rule relative to the unconstrained Gaussian filter.

## Smoothing and discontinuities

RTS smoothing revises estimates backwards using later accepted measurements in the same model block. The recursion starts at the last filtered state. At step $k$ use the smoothing gain $G_k=P_{k|k}F_{k+1}^\mathsf{T} P_{k+1|k}^{-1}$, again via a Cholesky solve.

$$
\hat{x}_{k|T}=\hat{x}_{k|k}+G_k(\hat{x}_{k+1|T}-\hat{x}_{k+1|k}),
\qquad
P_{k|T}=P_{k|k}+G_k(P_{k+1|T}-P_{k+1|k})G_k^\mathsf{T}.
$$

A source segment boundary always starts a new block. A gap occurs when the elapsed time between adjacent timestamps or consecutive available positions in a source segment exceeds the configured threshold. Missing timestamps between distant observations stay unpositioned. Leading or trailing timestamps with no coordinate get no estimate. Within a continuous block, the model can estimate positions for short missing runs.

If too much time passes without an accepted observation during filtering, the app discards predictions after the last accepted observation in that run and restarts the estimator on the next available position. A restart breaks plotting, smoothing, statistics and exports. A short cluster of rejected measurements can retain model predictions and remains visibly marked. The motion profile’s speed limit flags observations and sets initial velocity uncertainty. It does not impose a speed constraint on the state.

## Anomalies and movement statistics

- **Unrealistic speed** flags the end of an original usable interval when its geodesic speed exceeds the profile limit.
- **Suspicious jump** flags the middle of three connected original samples when the two neighboring interval speeds exceed the limit and the bypass interval over the middle sample stays within the limit.
- **Stationary jitter** flags an interval whose corrected speed is at or below the stationary threshold while the original interval length exceeds the threshold distance by more than $\sigma$.
- **Innovation outlier** records a rejected position observation. **Recording gap**, **missing position**, and **estimator restart** record distinct sources of discontinuity or uncertainty.

An interval is usable when both endpoints have positions in the same continuous block with strictly increasing times. Original and corrected statistics use their respective usable intervals. Distance sums ellipsoidal geodesic interval lengths. Usable duration sums the associated elapsed times. Average speed equals distance divided by usable duration, and maximum speed is the largest interval distance divided by elapsed time. The speed plot places interval speeds at their end times. Stationary time sums usable intervals with speed at or below the selected stationary threshold. CSV east and north velocities are state estimates, which differ from geodesic interval secant speeds. Different interval coverage can affect raw-versus-corrected totals.

## Reproducible experiments

`python -m scripts.experiment` generates stationary, 2 m/s straight-line, circular and repeated 90° turn paths with known synthetic ground truth. It uses separate deterministic random streams for scenarios with seeds 7, 19 and 41. The four sampling and per-axis Gaussian noise regimes are (0.35 s, 0.6 m), (1 s, 5 m), (nominal 2.5 s, 10 m), and (nominal 2.4 s, 0.2 m). For irregular scenarios, each step multiplies the nominal time by an independent uniform factor in [0.55, 1.45]. Each regime is run clean and with two injected displacements of about 82 m and 94 m, three missing observations, and a 65 s increment near the end. Each trajectory has 240 timestamps.

The four estimators are the original coordinates, a centered seven-sample position moving average that stays within recording blocks, the forward Kalman filter and the RTS smoother. The filter uses the Walking acceleration density and gate probability and the scenario's known measurement standard deviation. Experiments compute geodesic position RMSE on the intersection of valid rows across methods. They compute signed distance error on the same connected pairs, using the union of split points and the geodesic ground-truth distance on those pairs. The trajectory distortion check reports position RMSE near sharp turns (within two nominal sampling periods) and the signed distance error. The distance reference is the sampled geodesic path, which can differ from the length of the continuous synthetic curve.

The CSV includes every method, scenario, coverage count, error and gate count. See [the measured results and failure cases](docs/VALIDATION.md) and [the full experiment table](docs/experiment-results.csv).

## Complexity and limitations

For $N$ samples, geospatial conversion, anomaly detection, the Kalman pass, RTS and interval statistics are $O(N)$ for fixed state size. Stateful estimation uses $O(N)$ result and covariance storage, and the smoother keeps prediction buffers for the current continuous block. GPX/CSV input, plotting and exports also use bounded storage within the input limits.

GeoTrace processes 2D data with isotropic measurement noise and a constant-velocity model. Acceleration, changing measurement variance and abrupt heading changes can cause lag, corner cutting or rejection of good fixes. Multipath and persistent drift can look like coherent movement. Startup and restarts are sensitive to their first measurement. During poorly observed motion there may be several plausible trajectories. A lower distance estimate, a smoother path, or synthetic improvement does not establish accuracy on a real GPS recording.
