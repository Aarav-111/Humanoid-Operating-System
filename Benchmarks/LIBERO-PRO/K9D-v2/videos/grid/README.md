# All 10,000 episodes in one film

The film shows every episode of the official K9D-v2 run on LIBERO-PRO, 20 episodes per screen, 500 screens, 28 minutes 40 seconds at 1280 x 602. GitHub takes files of up to 100 MB, so the film is cut into five parts of under 50 MB. Play them in order.

| Part | Time in the film | Screens | First episode | Last episode | Size |
| --- | --- | :-: | --- | --- | --: |
| [Part 1](K9D-v2_all_10000_episodes_part1of5.mp4) | 0:00 to 5:45 | 0 to 61 | libero_10_env-0, episode 0 | libero_10_object-4, episode 39 | 33.4 MB |
| [Part 2](K9D-v2_all_10000_episodes_part2of5.mp4) | 5:45 to 11:33 | 62 to 124 | libero_10_object-4, episode 40 | libero_10_task-9, episode 49 | 35.1 MB |
| [Part 3](K9D-v2_all_10000_episodes_part3of5.mp4) | 11:33 to 17:24 | 125 to 255 | libero_goal_env-0, episode 0 | libero_object_env-2, episode 19 | 39.7 MB |
| [Part 4](K9D-v2_all_10000_episodes_part4of5.mp4) | 17:24 to 23:02 | 256 to 394 | libero_object_env-2, episode 20 | libero_spatial_env-7, episode 49 | 42.0 MB |
| [Part 5](K9D-v2_all_10000_episodes_part5of5.mp4) | 23:02 to 28:39 | 395 to 499 | libero_spatial_env-8, episode 0 | libero_spatial_task-9, episode 49 | 38.6 MB |

The parts were cut without re-encoding, at the nearest key frame, so a screen at a cut can begin at the end of one part and finish at the start of the next. The table lists each part by the screens that begin in it. Each episode's own video is in [`../episodes/`](../episodes/). `SHA256SUMS.txt` holds the checksum of each part.
