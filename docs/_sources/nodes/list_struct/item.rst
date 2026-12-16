List Item
=========

.. image:: https://user-images.githubusercontent.com/14288520/187971764-8db7c649-349a-4641-8eb5-7177e89875cd.png
  :target: https://user-images.githubusercontent.com/14288520/187971764-8db7c649-349a-4641-8eb5-7177e89875cd.png

Functionality
-------------

Select items from list based on index. The node is *data type agnostic*, meaning it makes no assumptions about the data you feed it. It should accepts any type of data native to Sverchok..

Inputs
------

+--------+--------------------------------------------------------------------------+
| Input  | Description                                                              |
+========+==========================================================================+
| Data   | The data - can be anything                                               |
+--------+--------------------------------------------------------------------------+
| Index  | Index of Item(s) to select, allows negative index python index           |
+--------+--------------------------------------------------------------------------+

Parameters
----------


**Level**

It is essentially how many chained element look-ups you do on a list. If ``SomeList`` has a considerable *nestedness* then you might access the most atomic element of the list doing ``SomeList[0][0][0][0]``. Levels in this case would be 4.

**Index**

A list of indexes of the items to select, allow negative index python indexing so that -1 the last element. The items doesn't have to be in order and a single item can be selected more than a single time.

Nested indices
--------------

Index may also contain nested groups, including mixed scalar and list
branches. Level still controls which lists in Data are indexed; nesting in
Index controls the structure of the selection.

For example, with Level 2::

    Data:  [[10, 20, 30, 40, 50]]
    Index: [1, [0, 2], [[3, 4]]]
    Item:  [20, [10, 30], [[40, 50]]]
    Other: [[10, 30, 40, 50], [20, 40, 50], [[10, 20, 30]]]

.. image:: https://github.com/user-attachments/assets/38ca62f8-6b6e-473a-a9ae-fd2979b9548b
  :target: https://github.com/user-attachments/assets/38ca62f8-6b6e-473a-a9ae-fd2979b9548b
  :alt: List Item with nested indices

Each flat index group selects from the same data list. Other contains its
complement in the original order; a scalar branch has its own complement.
An empty index group selects nothing and leaves all items in Other.

The existing list matching is unchanged for an outer list of index groups:
each group is matched to a data list, repeating the last group or data list
as necessary. An unwrapped flat or mixed index tree is applied to each data
list; when there is only one data list, no additional wrapper is added.
At Level 1, the conventional list of flat index groups still uses only
the first group, while an unwrapped or nested tree is applied directly.

For Python lists and tuples, out-of-range indices in flat groups are ignored;
an invalid scalar branch produces an empty Item branch. NumPy indexing
retains its existing out-of-range error behavior.

Outputs
-------

* **Item**, the selected items on the specified level.
* **Other**, the list with the selected items deleted.

Examples
--------

Trying various inputs, adjusting the parameters, and piping the output to a *Debug Print* (or stethoscope) node will be the fastest way to acquaint yourself with the inner workings of the *List Item* Node.

.. image:: https://user-images.githubusercontent.com/14288520/187971779-869195ac-8805-4a96-acee-48660b6096a8.png
  :target: https://user-images.githubusercontent.com/14288520/187971779-869195ac-8805-4a96-acee-48660b6096a8.png

* Number-> :doc:`Number Range </nodes/number/number_range>`
* Text-> :doc:`Stethoscope </nodes/text/stethoscope_v28>`

.. image:: https://user-images.githubusercontent.com/14288520/187973547-84721898-e7e1-4a98-b3ce-aa8ab9cf9165.png
  :target: https://user-images.githubusercontent.com/14288520/187973547-84721898-e7e1-4a98-b3ce-aa8ab9cf9165.png

* Number-> :doc:`Number Range </nodes/number/number_range>`
* Text-> :doc:`Stethoscope </nodes/text/stethoscope_v28>`
