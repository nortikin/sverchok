from sverchok.utils.testing import NodeProcessTestCase


class SurfaceFrameTests(NodeProcessTestCase):
    node_bl_idname = "SvSurfaceNormalsNode"
    connect_output_sockets = ["Matrix"]

    def test_out_of_domain_coordinates(self):
        plane = self.tree.nodes.new("SvExPlaneSurfaceNode")
        plane.u_min, plane.u_max = -1, 2
        plane.v_min, plane.v_max = 3, 5
        self.tree.links.new(plane.outputs["Surface"], self.node.inputs["Surface"])
        plane.process()
        self.node.inputs["Surface"].sv_set(plane.outputs["Surface"].sv_get())
        self.node.u_value, self.node.v_value = -1.5, 5.25

        for mode, expected in [
            ("NO", (-1.5, 5.25, 0)),
            ("CLAMP", (-1, 5, 0)),
            ("WRAP", (1.5, 3.25, 0)),
        ]:
            with self.subTest(mode=mode):
                self.node.clamp_mode = mode
                self.node.process()
                matrix = self.node.outputs["Matrix"].sv_get()[0]
                self.assertEqual(tuple(matrix.translation), expected)
