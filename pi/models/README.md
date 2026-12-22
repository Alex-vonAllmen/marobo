# Models

| File | What | Source | Licence |
|---|---|---|---|
| `face_detection_yunet_2023mar.onnx` | YuNet face detector, 232 589 bytes | [OpenCV model zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet), unchanged | MIT, `LICENSE-yunet.txt` |
| `toy_eye_mobilenetv2.onnx` | MobileNetV2, trained on ImageNet. Turns a picture into 1280 numbers, 8 844 253 bytes | [OpenCV model zoo](https://github.com/opencv/opencv_zoo/tree/main/models/image_classification_mobilenet), file `image_classification_mobilenetv2_2022apr.onnx`. **Changed**: the last layers, which name one of 1000 things, are cut off after the average pooling | Apache 2.0, `LICENSE-mobilenet.txt` |
| `toy_eye_average.npy` | The average of these numbers over 960 photos of things in a hand, 2 688 bytes | Computed for this project from pictures of the [CORe50](https://vlomonaco.github.io/core50/) data set. No picture is included | The data set is CC BY 4.0: V. Lomonaco, D. Maltoni, 2017 |

SHA-256:

```
8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4  face_detection_yunet_2023mar.onnx
bfa8f7bdd68ff12b519fe81f420ba370904b33b6580b01fb907bd05a3b6959cc  toy_eye_mobilenetv2.onnx
28fd85c527e30e9e84aeb1b0dd875fdf38ded9e2accd6e79f6b005083e22f18c  toy_eye_average.npy
```
